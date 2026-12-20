"""Media: upload from bytes, alt text and caption, and upload limits."""

import random
import struct
import sys
import zlib

from wpcapture import COMPOSE_DIR, Client, app_password, basic, save


def png(width: int, height: int, noisy: bool = False) -> bytes:
    rng = random.Random(260)
    rows = b"".join(
        b"\x00"
        + (bytes(rng.randrange(256) for _ in range(width * 3)) if noisy else bytes((40, 120, 200)) * width)
        for _ in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


editor = Client(basic("editor", app_password("editor")))
phase = sys.argv[1] if len(sys.argv) > 1 else "upload"

if phase == "upload":
    body = png(1200, 800)
    ex = save(
        "media",
        "upload-bytes",
        editor.send(
            "POST",
            "/wp-json/wp/v2/media",
            data=body,
            headers={
                "Content-Type": "image/png",
                "Content-Disposition": 'attachment; filename="pricing-table.png"',
            },
        ),
        "Upload from raw bytes with Content-Type and Content-Disposition. 201 with the "
        "attachment id, source_url and the generated sizes in media_details.",
    )
    media_id = ex["response"]["json"]["id"]
    save(
        "media",
        "set-alt-and-caption",
        editor.send(
            "POST",
            f"/wp-json/wp/v2/media/{media_id}",
            json_body={"alt_text": "Pricing table for three plans", "caption": "Prices as of December 2026"},
        ),
        "Alt text and caption are set with a second request on the attachment.",
    )
    save(
        "media",
        "upload-bytes-with-alt-in-query",
        editor.send(
            "POST",
            "/wp-json/wp/v2/media?alt_text=Chart%20of%20results&caption=Source%3A%20our%20test",
            data=png(640, 480),
            headers={"Content-Type": "image/png", "Content-Disposition": 'attachment; filename="chart.png"'},
        ),
        "Alt text and caption can ride on the upload itself as query parameters.",
    )
    save(
        "media",
        "upload-no-disposition",
        editor.send("POST", "/wp-json/wp/v2/media", data=png(10, 10), headers={"Content-Type": "image/png"}),
        "Without Content-Disposition WordPress refuses the upload.",
    )
    save(
        "media",
        "upload-wrong-type",
        editor.send(
            "POST",
            "/wp-json/wp/v2/media",
            data=b"not really an image",
            headers={"Content-Type": "image/png", "Content-Disposition": 'attachment; filename="fake.png"'},
        ),
        "Bytes that are not the type they claim.",
    )
    contrib = Client(basic("contributor", app_password("contributor")))
    save(
        "media",
        "upload-as-contributor",
        contrib.send(
            "POST",
            "/wp-json/wp/v2/media",
            data=png(10, 10),
            headers={"Content-Type": "image/png", "Content-Disposition": 'attachment; filename="c.png"'},
        ),
        "A Contributor has no upload_files capability.",
    )
    print("media id", media_id)

elif phase == "limit-apache":
    save(
        "media",
        "upload-413-request-body-limit",
        editor.send(
            "POST",
            "/wp-json/wp/v2/media",
            data=png(400, 400, noisy=True),
            headers={"Content-Type": "image/png", "Content-Disposition": 'attachment; filename="big.png"'},
        ),
        "The web server's request body limit (Apache LimitRequestBody 100 KB here) answers "
        "413 with an HTML page before WordPress runs.",
        text_limit=400,
    )

elif phase == "limit-php":
    save(
        "media",
        "upload-over-php-post-max-size",
        editor.send(
            "POST",
            "/wp-json/wp/v2/media",
            data=png(400, 400, noisy=True),
            headers={"Content-Type": "image/png", "Content-Disposition": 'attachment; filename="big.png"'},
        ),
        "PHP post_max_size set to 100K: a raw-body upload of 480 KB still succeeds, because "
        "PHP's limit only empties form fields, not php://input. Only the web server's limit "
        "(see upload-413-request-body-limit) stops it.",
    )

elif phase == "limit-wp":
    save(
        "media",
        "upload-over-wordpress-limit",
        editor.send(
            "POST",
            "/wp-json/wp/v2/media",
            data=png(400, 400, noisy=True),
            headers={"Content-Type": "image/png", "Content-Disposition": 'attachment; filename="big.png"'},
        ),
        "WordPress upload_size_limit filter set to 100 KB: not enforced on REST uploads on a "
        "single site (the controller's check_upload_size only runs on multisite). The 480 KB "
        "upload succeeds.",
    )

print(COMPOSE_DIR.name)
