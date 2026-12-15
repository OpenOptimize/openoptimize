# 0027: Strip camera metadata from uploaded images

**Status:** accepted (2026-12-16)

## Context

Anyone with an uploaded image's address can download it. The original file
could include the photo's location, capture time or camera details.

## Decision

Keep the encoded image data in its original format and copy only the
container records that the format needs to display it. This preserves the
colour and transparency controls and animation frames. If JPEG, PNG or WebP
EXIF supplies a display rotation or flip, write a fresh orientation tag with
that value. Drop other EXIF, descriptive text, comments, XMP, and data after
the image ends. Keep embedded ICC colour profiles so colours display as
intended. These profiles can still carry device manufacturer and model details.

Use Pillow (MIT-CMU) to decode the cleaned image, including each frame, before
storing it. Its decompression-bomb check and a one-billion-pixel limit across
an animation's frames bound the decoding work. Invalid images get the same
response as unsupported formats.

## Consequences

The stored file retains its original dimensions and compression. Uploads
made before this change can still carry private metadata. A pasted image
address still points to the original site.
