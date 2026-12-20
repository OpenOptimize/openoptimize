"""SEO plugins: detection, and writing the SEO title and meta description.

Run once per plugin: `python3 seo.py <plugin>`. Each run activates only that
plugin, makes a fresh post as an Editor and as an Author, tries the plugin's
write paths with an application password, then reads the result back three
ways: the stored post meta, the plugin's own REST output and the page's
<head> as a visitor sees it.
"""

import html
import json
import re
import sys

from wpcapture import OUT, Client, app_password, basic, save, wp

PLUGINS = {
    "yoast": "wordpress-seo",
    "rankmath": "seo-by-rank-math",
    "aioseo": "all-in-one-seo-pack",
    "seopress": "wp-seopress",
    "tsf": "autodescription",
}
PLUGIN_FILES = {
    "yoast": "wordpress-seo/wp-seo.php",
    "rankmath": "seo-by-rank-math/rank-math.php",
    "aioseo": "all-in-one-seo-pack/all_in_one_seo_pack.php",
    "seopress": "wp-seopress/seopress.php",
    "tsf": "autodescription/autodescription.php",
}
META_KEYS = {
    "yoast": ("_yoast_wpseo_title", "_yoast_wpseo_metadesc"),
    "rankmath": ("rank_math_title", "rank_math_description"),
    "aioseo": ("_aioseo_title", "_aioseo_description"),
    "seopress": ("_seopress_titles_title", "_seopress_titles_desc"),
    "tsf": ("_genesis_title", "_genesis_description"),
}
# The <head> lines a fixture keeps: the title, the meta description and the
# comment each plugin prints to mark its output.
KEPT_HEAD_LINES = (
    r"<title[^>]*>.*?</title>|<meta name=\"description\"[^>]*>"
    r"|<!-- [^>]*(?:SEO|Yoast|Rank Math|SEOPress|All in One)[^>]*-->"
)
TITLE = "Pricing guide for 2027 | Spike"
DESC = "What each plan costs, what's included, and how to choose one."

name = sys.argv[1]
slug = PLUGINS[name]
wp("plugin", "deactivate", "--all")
wp("plugin", "activate", slug)
if name == "rankmath":
    # A fresh Rank Math loads nothing until its setup is skipped or an account
    # is connected. This is the option its own "Skip" button sets.
    wp("option", "update", "rank_math_registration_skip", "1")

group = f"seo-{name}"
editor = Client(basic("editor", app_password("editor")))
author = Client(basic("author", app_password("author")))
admin = Client(basic("admin", app_password("admin")))
anon = Client()

save(
    group,
    "detect-rest-root",
    anon.send("GET", "/wp-json/?_fields=namespaces"),
    "Detection: the namespaces in the REST root, as a logged-out visitor sees them.",
)
save(
    group,
    "detect-plugins-as-editor",
    editor.send("GET", "/wp-json/wp/v2/plugins?_fields=plugin,status,version"),
    "Detection: /wp/v2/plugins needs activate_plugins, so an Editor gets 403.",
)
save(
    group,
    "detect-plugins-as-admin",
    admin.send("GET", "/wp-json/wp/v2/plugins?status=active&_fields=plugin,name,status,version"),
    "Detection: an Administrator can list active plugins and versions.",
)


def new_post(client: Client, who: str) -> int:
    ex = client.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={
            "title": f"Pricing guide ({name}, {who})",
            "status": "publish",
            "content": "<!-- wp:paragraph -->\n<p>Plans and prices.</p>\n<!-- /wp:paragraph -->",
        },
    )
    return ex["response"]["json"]["id"]


def stored(post_id: int) -> dict[str, str]:
    keys = META_KEYS[name]
    # AIOSEO keeps its fields in its own table, so its post meta reads empty.
    found = json.loads(wp("post", "meta", "list", str(post_id), "--format=json") or "[]")
    values = {m["meta_key"]: m["meta_value"] for m in found}
    return {k: values.get(k) for k in keys}


def head(post_id: int, label: str) -> dict:
    link = wp("post", "list", f"--p={post_id}", "--post_type=any", "--field=url")
    ex = anon.send("GET", link)
    if ex["response"]["status"] != 200:
        raise RuntimeError(f"{link} answered {ex['response']['status']}")
    # Only the page's <head> counts: the same words in the body prove nothing.
    whole = ex["response"]["text"] or ""
    if "</head>" not in whole.lower():
        raise RuntimeError(f"{link} has no </head>, so the page can't be checked")
    page = whole[: whole.lower().find("</head>")]
    # Comments and scripts can hold the same words without the page showing them.
    visible = re.sub(r"(?is)<!--.*?-->|<script\b.*?</script>", "", page)
    title = re.search(r"<title[^>]*>(.*?)</title>", visible, re.S)
    desc = re.search(r'<meta name="description" content="([^"]*)"', visible)
    ex["response"]["text"] = "\n".join(re.findall(KEPT_HEAD_LINES, page, re.S))
    shown = {
        "title": html.unescape(title.group(1)) if title else None,
        "description": html.unescape(desc.group(1)) if desc else None,
    }
    save(
        group,
        f"head-{label}",
        ex,
        "The post's <head> as a visitor sees it (only the title, "
        "meta description and plugin marker lines are kept).",
        text_limit=2000,
        shown=shown,
        stored_meta=stored(post_id),
    )
    return shown


results: dict[str, dict] = {}


def attempt(label: str, client: Client, post_id: int, method: str, path: str, body: dict, note: str) -> None:
    ex = save(group, label, client.send(method, path, json_body=body), note)
    shown = head(post_id, label)
    results[label] = {
        "status": ex["response"]["status"],
        "stored": stored(post_id),
        "shown": shown,
        "written": shown["title"] == TITLE and shown["description"] == DESC,
    }


def create_attempt(label: str, fields: dict, note: str) -> None:
    """Send the SEO fields in the request that creates the post."""
    body = {"title": f"Created with fields ({label})", "status": "publish", **fields}
    ex = save(group, label, editor.send("POST", "/wp-json/wp/v2/posts", json_body=body), note)
    created = ex["response"]["json"]["id"]
    shown = head(created, label)
    results[label] = {
        "status": ex["response"]["status"],
        "stored": stored(created),
        "shown": shown,
        "written": shown == {"title": TITLE, "description": DESC},
    }


t_key, d_key = META_KEYS[name]
core_meta = {"meta": {t_key: TITLE, d_key: DESC}}

editor_post = new_post(editor, "editor")
save(
    group,
    "detect-post-fields",
    editor.send("GET", f"/wp-json/wp/v2/posts/{editor_post}?context=edit"),
    "Detection: fields and meta keys the plugin adds to a post in the edit context.",
    text_limit=0,
)
attempt(
    "write-core-meta-as-editor",
    editor,
    editor_post,
    "POST",
    f"/wp-json/wp/v2/posts/{editor_post}",
    core_meta,
    f"Writing {t_key} and {d_key} through the post's core meta field as an Editor.",
)

if name == "rankmath":
    post = new_post(editor, "editor-route")
    attempt(
        "write-route-as-editor",
        editor,
        post,
        "POST",
        "/wp-json/rankmath/v1/updateMeta",
        {"objectType": "post", "objectID": post, "meta": {t_key: TITLE, d_key: DESC}},
        "Rank Math's own updateMeta route, as an Editor.",
    )
    post = new_post(author, "author-route")
    attempt(
        "write-route-as-author",
        author,
        post,
        "POST",
        "/wp-json/rankmath/v1/updateMeta",
        {"objectType": "post", "objectID": post, "meta": {t_key: TITLE, d_key: DESC}},
        "Rank Math's own updateMeta route, as an Author on their own post.",
    )
elif name == "aioseo":
    post = new_post(editor, "editor-route")
    attempt(
        "write-route-as-editor",
        editor,
        post,
        "POST",
        "/wp-json/aioseo/v1/post",
        {"id": post, "title": TITLE, "description": DESC},
        "All in One SEO's own post route (what its editor sidebar saves to), as an Editor.",
    )
    post = new_post(author, "author-route")
    attempt(
        "write-route-as-author",
        author,
        post,
        "POST",
        "/wp-json/aioseo/v1/post",
        {"id": post, "title": TITLE, "description": DESC},
        "All in One SEO's own post route, as an Author on their own post.",
    )
    post = new_post(editor, "editor-field")
    attempt(
        "write-rest-field-as-editor",
        editor,
        post,
        "POST",
        f"/wp-json/wp/v2/posts/{post}",
        {"aioseo_meta_data": {"title": TITLE, "description": DESC}},
        "Sending aioseo_meta_data on the core post route: All in One SEO saves it.",
    )
    create_attempt(
        "write-rest-field-on-create",
        {"aioseo_meta_data": {"title": TITLE, "description": DESC}},
        "Sending aioseo_meta_data in the create request itself.",
    )
elif name == "seopress":
    post = new_post(editor, "editor-route")
    attempt(
        "write-route-as-editor",
        editor,
        post,
        "PUT",
        f"/wp-json/seopress/v1/posts/{post}/title-description-metas",
        {"title": TITLE, "description": DESC},
        "SEOPress's own title-description-metas route, as an Editor.",
    )
    post = new_post(author, "author-core-meta")
    attempt(
        "write-core-meta-as-author",
        author,
        post,
        "POST",
        f"/wp-json/wp/v2/posts/{post}",
        core_meta,
        "SEOPress meta through core meta, as an Author on their own post.",
    )
    create_attempt(
        "write-core-meta-on-create", core_meta, "Sending the SEOPress fields in the create request itself."
    )
elif name == "yoast":
    post = new_post(author, "author-core-meta")
    attempt(
        "write-core-meta-as-author",
        author,
        post,
        "POST",
        f"/wp-json/wp/v2/posts/{post}",
        core_meta,
        "Yoast meta through core meta, as an Author on their own post.",
    )
    create_attempt(
        "write-core-meta-on-create", core_meta, "Sending the Yoast fields in the create request itself."
    )
elif name == "tsf":
    post = new_post(author, "author-core-meta")
    attempt(
        "write-core-meta-as-author",
        author,
        post,
        "POST",
        f"/wp-json/wp/v2/posts/{post}",
        core_meta,
        "The SEO Framework's meta keys through core meta, as an Author on their own post.",
    )

summary = {
    "name": "summary",
    "kind": "summary",
    "plugin": slug,
    # Some plugins swallow WP-CLI's own output, so read the version from the plugin's header.
    "version": wp("eval", f"echo get_plugin_data(WP_PLUGIN_DIR . '/{PLUGIN_FILES[name]}')['Version'];"),
    "wordpress": wp("core", "version"),
    "asked_for": {"title": TITLE, "description": DESC},
    "attempts": results,
}
(OUT / group / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
for label, r in results.items():
    print(f"  {label}: {r['status']} written={r['written']} shown={r['shown']}")
wp("plugin", "deactivate", slug)
