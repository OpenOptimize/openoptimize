"""Which Yoast SEO releases expose their SEO title and description in core REST meta.

Installs each release in turn, asks for a post's meta as an Editor, then puts
the tested release back.
"""

import json

from wpcapture import OUT, Client, app_password, basic, wp

RELEASES = ["25.0", "27.0", "27.3", "27.6", "27.7", "27.8", "27.9", "28.0", "29.0", "29.1"]

editor = Client(basic("editor", app_password("editor")))
wp("plugin", "deactivate", "--all")
post = editor.send("POST", "/wp-json/wp/v2/posts", json_body={"title": "Yoast versions", "status": "draft"})
post_id = post["response"]["json"]["id"]
found = {}
for release in RELEASES:
    wp("plugin", "install", "wordpress-seo", f"--version={release}", "--force", "--activate")
    meta = editor.send("GET", f"/wp-json/wp/v2/posts/{post_id}?context=edit&_fields=meta")
    if meta["response"]["status"] != 200 or "meta" not in (meta["response"]["json"] or {}):
        raise RuntimeError(f"Yoast {release}: unexpected answer {meta['response']}")
    keys = meta["response"]["json"]["meta"]
    found[release] = "_yoast_wpseo_title" in keys and "_yoast_wpseo_metadesc" in keys
    print(release, found[release])
wp("plugin", "install", "wordpress-seo", "--version=29.1", "--force")
wp("plugin", "deactivate", "--all")
(OUT / "seo-yoast" / "rest-meta-by-version.json").write_text(
    json.dumps(
        {
            "name": "rest-meta-by-version",
            "kind": "wp-cli",
            "note": "Whether _yoast_wpseo_title and _yoast_wpseo_metadesc appear in a post's core REST "
            "meta (and so can be written there), by Yoast SEO release. They first appear in 27.7.",
            "results": found,
        },
        indent=2,
    )
    + "\n"
)
