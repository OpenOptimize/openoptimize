"""Strip metadata by copying image data and display-critical container records."""

from __future__ import annotations

import re
import warnings
from collections.abc import Iterator
from io import BytesIO
from struct import error as StructError
from zlib import crc32

from PIL import ExifTags, Image, ImageSequence

# Controls that affect pixels, transparency, display and animation.
_PNG_DISPLAY = {
    b"IHDR",
    b"PLTE",
    b"IDAT",
    b"IEND",
    b"tRNS",
    b"gAMA",
    b"cHRM",
    b"sRGB",
    b"iCCP",
    b"bKGD",
    b"sBIT",
    b"pHYs",
    b"cICP",
    b"mDCv",
    b"cLLi",
    b"acTL",
    b"fcTL",
    b"fdAT",
}
_WEBP_FRAME = {b"VP8 ", b"VP8L", b"ALPH"}
_GIF_LOOP_EXTENSIONS = {b"\x21\xff\x0bNETSCAPE2.0\x03\x01", b"\x21\xff\x0bANIMEXTS1.0\x03\x01"}
_JPEG_SCAN_END = re.compile(rb"\xff[^\x00\xff\xd0-\xd7]")
# Charge the whole canvas for each frame to bound animation decoding work.
_MAX_DECODED_PIXELS = 1_000_000_000


def _orientation(payload: bytes) -> bytes:
    """Keep the display transform without copying any camera-supplied EXIF bytes."""
    source = Image.Exif()
    source.load(payload)
    value = source.get(ExifTags.Base.Orientation)
    if type(value) is not int or value not in range(2, 9):
        return b""
    clean = Image.Exif()
    clean[ExifTags.Base.Orientation] = value
    return clean.tobytes()


def _png(data: bytes) -> bytes:
    result = BytesIO()
    result.write(data[:8])
    offset = 8
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset : offset + 4], "big")
        end = offset + 12 + size
        if end > len(data):
            break
        chunk = data[offset + 4 : end - 4]
        kind = chunk[:4]
        if crc32(chunk) != int.from_bytes(data[end - 4 : end], "big"):
            raise ValueError("Invalid PNG checksum")
        if offset == 8 and kind != b"IHDR":
            raise ValueError("Missing PNG header")
        if kind in _PNG_DISPLAY:
            result.write(data[offset:end])
        elif kind == b"eXIf" and (exif := _orientation(chunk[4:])):
            clean = b"eXIf" + exif[6:]
            result.write((len(clean) - 4).to_bytes(4, "big") + clean + crc32(clean).to_bytes(4, "big"))
        elif kind[0] & 0x20 == 0:
            raise ValueError("Unknown critical PNG chunk")
        if kind == b"IEND" and size == 0:
            return result.getvalue()
        offset = end
    raise ValueError("Missing PNG end chunk")


def _jpeg(data: bytes) -> bytes:
    result = BytesIO()
    result.write(data[:2])
    offset = 2
    while offset < len(data):
        start = offset
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset == start or offset == len(data):
            break
        marker = data[offset]
        offset += 1
        if marker == 0xD9:  # End of image, followed only by information we do not store.
            result.write(data[start:offset])
            return result.getvalue()
        size = int.from_bytes(data[offset : offset + 2], "big")
        end = offset + size
        if size < 2 or end > len(data):
            break
        payload = data[offset + 2 : end]
        if marker == 0xE0 and size >= 16 and payload.startswith(b"JFIF\0"):
            # Retain the colour/density header but discard any embedded thumbnail.
            result.write(b"\xff\xe0\0\x10" + payload[:12] + b"\0\0")
        elif marker == 0xE1 and payload.startswith(b"Exif\0\0"):
            if exif := _orientation(payload):
                result.write(b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif)
        elif (
            (marker == 0xE2 and payload.startswith(b"ICC_PROFILE\0"))
            or (marker == 0xEE and size == 14 and payload.startswith(b"Adobe"))
            or (marker != 0xFE and not 0xE0 <= marker <= 0xEF)
        ):
            result.write(data[start:end])
        offset = end
        if marker == 0xDA:  # A progressive JPEG can have several scans with markers between them.
            match = _JPEG_SCAN_END.search(data, offset)
            if match is None:
                break
            offset = match.start()
            result.write(data[end:offset])
    raise ValueError("Missing JPEG end marker")


def _gif_subblocks(data: bytes, offset: int) -> int:
    while offset < len(data):
        size = data[offset]
        offset += 1
        if size == 0:
            return offset
        offset += size
    raise ValueError("Incomplete GIF block")


def _gif_colour_table(flags: int) -> int:
    return 3 * (2 << (flags & 7)) if flags & 0x80 else 0


def _gif(data: bytes) -> bytes:
    offset = 13 + _gif_colour_table(data[10])
    result = BytesIO()
    result.write(data[:offset])
    while offset < len(data):
        start = offset
        marker = data[offset]
        if marker == 0x3B:
            result.write(b";")
            return result.getvalue()
        if marker == 0x2C:
            # Nine descriptor bytes followed by the local colour table and LZW code size.
            offset += 11 + _gif_colour_table(data[offset + 9])
            offset = _gif_subblocks(data, offset)
            result.write(data[start:offset])
        elif marker == 0x21:
            label = data[offset + 1]
            offset = _gif_subblocks(data, offset + 2)
            block = data[start:offset]
            graphic_control = label == 0xF9
            if graphic_control and (len(block) != 8 or block[2] != 4):
                raise ValueError("Invalid GIF graphics control")
            loop_control = len(block) == 19 and block[:16] in _GIF_LOOP_EXTENSIONS
            if graphic_control or loop_control or label == 0x01:
                result.write(block)
        else:
            break
    raise ValueError("Missing GIF trailer")


def _webp_chunks(data: bytes, offset: int, limit: int) -> Iterator[tuple[bytes, bytes]]:
    while offset + 8 <= limit:
        kind = data[offset : offset + 4]
        size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        end = offset + 8 + size
        if end + (size % 2) > limit:
            raise ValueError("Incomplete WebP chunk")
        yield kind, data[offset + 8 : end]
        offset = end + (size % 2)
    if offset != limit:
        raise ValueError("Incomplete WebP chunk header")


def _webp_chunk(kind: bytes, payload: bytes) -> bytes:
    size = len(payload)
    return kind + size.to_bytes(4, "little") + payload + bytes(size % 2)


def _webp(data: bytes) -> bytes:
    limit = int.from_bytes(data[4:8], "little") + 8
    if not 12 <= limit <= len(data):
        raise ValueError("Incomplete WebP container")
    result = BytesIO()
    result.write(b"WEBP")
    exif = b""
    for kind, payload in _webp_chunks(data, 12, limit):
        if kind == b"VP8X":
            if len(payload) != 10:
                raise ValueError("Invalid WebP extended header")
            # Clear the EXIF and XMP flags together with their chunks.
            result.write(_webp_chunk(kind, bytes([payload[0] & ~0x0C]) + payload[1:]))
        elif kind == b"EXIF":
            exif = _orientation(payload)
        elif kind == b"ANMF":
            header_size = 16
            if len(payload) < header_size:
                raise ValueError("Incomplete WebP frame")
            # A frame can also contain unknown chunks alongside its image data.
            frame = b"".join(
                _webp_chunk(tag, content)
                for tag, content in _webp_chunks(payload, header_size, len(payload))
                if tag in _WEBP_FRAME
            )
            result.write(_webp_chunk(kind, payload[:header_size] + frame))
        elif kind in _WEBP_FRAME or kind in (b"ICCP", b"ANIM"):
            result.write(_webp_chunk(kind, payload))
    output = result.getvalue()
    if exif and output[4:8] == b"VP8X":
        # Update the extended header after deciding whether any EXIF survived.
        output = output[:12] + bytes([output[12] | 0x08]) + output[13:] + _webp_chunk(b"EXIF", exif)
    return b"RIFF" + len(output).to_bytes(4, "little") + output


_FORMATS = {
    "image/png": ("PNG", _png),
    "image/jpeg": ("JPEG", _jpeg),
    "image/gif": ("GIF", _gif),
    "image/webp": ("WEBP", _webp),
}


def clean_image(data: bytes, kind: str) -> bytes:
    """Return a decodable image with private metadata removed or raise ValueError."""
    format, clean = _FORMATS[kind]
    try:
        data = clean(data)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=[format]) as image:
                decoded_pixels = 0
                for frame in ImageSequence.Iterator(image):
                    decoded_pixels += frame.width * frame.height
                    if decoded_pixels > _MAX_DECODED_PIXELS:
                        raise ValueError("Image has too many decoded pixels")
                    frame.load()
    except (
        EOFError,
        IndexError,
        OSError,
        OverflowError,
        StructError,
        SyntaxError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise ValueError("Invalid image") from error
    return data
