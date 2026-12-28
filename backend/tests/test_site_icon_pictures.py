"""What is taken for a website's icon, and which addresses are taken for a website. See
docs/decisions/0098. Nothing here needs the database."""

import io
import struct
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image

from sites import icons

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def drawn(kind: str = "PNG", size: tuple[int, int] = (32, 32), colour: str = "red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, kind)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["PNG", "ICO", "JPEG", "GIF", "WEBP"])
def test_real_pictures_are_drawn_again_as_a_small_png(kind):
    raw = drawn(kind, (200, 200))
    kept = icons.picture(raw)
    image = Image.open(io.BytesIO(kept))
    assert image.format == "PNG" and max(image.size) == 64
    assert kept != raw


def ico_of(inside: bytes) -> bytes:
    return (
        struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 16, 16, 0, 0, 1, 32, len(inside), 22) + inside
    )


@pytest.mark.parametrize(
    "raw",
    [
        SVG,
        b'<?xml version="1.0"?>' + SVG,
        b"<html><script>alert(1)</script></html>",
        b"",
        b"BM" + b"\0" * 60,
        drawn()[:40],
        b"\x89PNG\r\n\x1a\n" + SVG,
        drawn(size=(2000, 2000)),
        ico_of(drawn(size=(2000, 2000))),
        ico_of(struct.pack("<Iii", 40, 30_000, 60_000)),
        ico_of(b""),
        b"\x00\x00\x01\x00",
    ],
    ids=[
        "svg", "xml", "html", "empty", "bmp", "cut short", "svg behind a png's first bytes", "too wide",
        "wide png in an ico", "wide bitmap in an ico", "empty ico", "ico with no list",
    ],
)  # fmt: skip
def test_anything_else_is_no_icon(raw):
    assert icons.picture(raw) is None


def test_what_follows_a_picture_in_its_file_is_not_kept():
    assert b"script" not in icons.picture(drawn() + SVG)


def test_a_trickle_is_given_up_on(monkeypatch):
    clock = iter([0.0, 1.0, 99.0])
    monkeypatch.setattr(icons, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    slow = httpx.MockTransport(lambda _: httpx.Response(200, content=iter([b"a" * 20_000, b"b" * 20_000])))
    with httpx.Client(transport=slow) as client, pytest.raises(icons.Unsure):
        icons.fetch(client, "example.com")


@pytest.mark.parametrize(
    "address",
    [
        "http://localhost/", "http://127.0.0.1/", "http://10.0.0.1/", "http://[::1]/", "http://2130706433/",
        "http://printer.local/", "http://intranet/", "ftp://example.com/", "javascript:alert(1)",
        "example.com", "https:///x", "http://[bad/", "https://exa mple.com/", "https://a_b.example.com/",
        None, 7,
    ],
)  # fmt: skip
def test_only_public_web_names_are_looked_up(address):
    assert icons.host_of(address) is None


def test_a_host_is_read_from_an_address_in_one_spelling():
    assert icons.host_of("https://WWW.Example.com:8443/a?b#c") == "example.com"
    assert icons.host_of("https://user:pw@example.com&size=9@evil.example/") == "evil.example"
    assert icons.host_of("https://bücher.example/") == "xn--bcher-kva.example"
