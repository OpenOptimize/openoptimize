"""Posts and pages: statuses, slugs, modified_gmt, trash and delete."""

import datetime
import json
import time

from wpcapture import OUT, SITE, Client, app_password, basic, save, wp

wp("option", "update", "timezone_string", "Australia/Sydney")
editor = Client(basic("editor", app_password("editor")))
author = Client(basic("author", app_password("author")))
contributor = Client(basic("contributor", app_password("contributor")))

save(
    "posts",
    "rest-root-site-timezone",
    editor.send("GET", "/wp-json/?_fields=name,timezone_string,gmt_offset"),
    "The site's time zone from the REST root, used to show and send scheduled dates.",
)

# Scheduled dates must stay in the future whenever this is rerun.
NEXT_YEAR = datetime.date.today().year + 1

markup = json.loads((OUT / "blocks" / "markup.json").read_text())
guides = wp("term", "list", "category", "--name=Guides", "--field=term_id")
seo = wp("term", "list", "post_tag", "--name=seo", "--field=term_id")
image = wp("post", "list", "--post_type=attachment", "--name=pricing-table", "--field=ID")
image_url = wp("eval", f"echo wp_get_attachment_url({image});")
# The markup was written against media id 8 uploaded in December 2026; point it
# at this run's upload, whatever month that lands in.
content = (
    "\n\n".join(c["markup"] for c in markup["cases"].values())
    .replace("{{SITE}}/wp-content/uploads/2026/12/pricing-table.png", image_url)
    .replace("{{SITE}}", SITE)
    .replace('"id":8,', f'"id":{image},')
    .replace("wp-image-8", f"wp-image-{image}")
)

full = save(
    "posts",
    "create-draft-every-block",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={
            "title": "Every block the draft can hold",
            "content": content,
            "status": "draft",
            "slug": "every-block",
            "excerpt": "A short summary for archive pages.",
            "categories": [int(guides)],
            "tags": [int(seo)],
            "featured_media": int(image),
        },
    ),
    "A draft with every block in blocks/markup.json, a category, a tag, an excerpt and a "
    "featured image. The response is the edit context: content.raw is exactly what was sent.",
)
print("every-block post id", full["response"]["json"]["id"])

for status in ("draft", "pending", "publish", "private"):
    save(
        "posts",
        f"create-post-{status}",
        editor.send(
            "POST",
            "/wp-json/wp/v2/posts",
            json_body={
                "title": f"A {status} post",
                "content": "<!-- wp:paragraph -->\n<p>Body.</p>\n<!-- /wp:paragraph -->",
                "status": status,
                "slug": f"status-{status}",
            },
        ),
        f"Creating a post with status {status}.",
    )
save(
    "posts",
    "create-post-future",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={
            "title": "A scheduled post",
            "content": "",
            "status": "future",
            "date": f"{NEXT_YEAR}-03-01T09:30:00",
        },
    ),
    "Scheduled: date is the site's local time (Sydney here, +11:00 in March); WordPress works out date_gmt.",
)
save(
    "posts",
    "create-post-future-by-gmt",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={
            "title": "Scheduled by GMT",
            "content": "",
            "status": "future",
            "date_gmt": f"{NEXT_YEAR}-03-01T00:00:00",
        },
    ),
    "Scheduled with date_gmt instead; date comes back in the site's time.",
)
save(
    "posts",
    "create-post-future-past-date",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={
            "title": "Scheduled in the past",
            "content": "",
            "status": "future",
            "date": "2020-01-01T09:00:00",
        },
    ),
    "future with a date already gone: WordPress publishes it at once (status publish).",
)
save(
    "posts",
    "create-post-future-no-date",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={"title": "Scheduled with no date", "content": "", "status": "future"},
    ),
    "future with no date: published at once, because the date defaults to now.",
)

for status in ("draft", "pending", "future", "publish", "private"):
    body = {"title": f"A {status} page", "content": "", "status": status, "slug": f"page-{status}"}
    if status == "future":
        body["date"] = f"{NEXT_YEAR}-03-01T09:30:00"
    save(
        "posts",
        f"create-page-{status}",
        editor.send("POST", "/wp-json/wp/v2/pages", json_body=body),
        f"Creating a page with status {status}.",
    )

# Roles.
save(
    "posts",
    "author-publish",
    author.send("POST", "/wp-json/wp/v2/posts", json_body={"title": "Author publishes", "status": "publish"}),
    "An Author can publish their own posts.",
)
save(
    "posts",
    "author-create-page",
    author.send("POST", "/wp-json/wp/v2/pages", json_body={"title": "Author page", "status": "draft"}),
    "An Author can't create pages.",
)
save(
    "posts",
    "contributor-publish",
    contributor.send(
        "POST", "/wp-json/wp/v2/posts", json_body={"title": "Contributor publishes", "status": "publish"}
    ),
    "A Contributor can't publish.",
)
save(
    "posts",
    "contributor-pending",
    contributor.send(
        "POST", "/wp-json/wp/v2/posts", json_body={"title": "Contributor submits", "status": "pending"}
    ),
    "A Contributor can submit for review.",
)
save(
    "posts",
    "contributor-category-on-post",
    contributor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={"title": "Contributor with a category", "status": "draft", "categories": [int(guides)]},
    ),
    "A Contributor can assign an existing category.",
)

# Slugs.
first = save(
    "posts",
    "slug-first",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={"title": "Pricing guide", "status": "publish", "slug": "pricing-guide"},
    ),
    "The first post asking for pricing-guide gets it.",
)
save(
    "posts",
    "slug-taken-publish",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={"title": "Pricing guide again", "status": "publish", "slug": "pricing-guide"},
    ),
    "A second published post asking for the same slug gets pricing-guide-2.",
)
draft = save(
    "posts",
    "slug-taken-draft",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={"title": "Pricing guide draft", "status": "draft", "slug": "pricing-guide"},
    ),
    "Over REST a draft asking for a taken slug is made unique at once (pricing-guide-3 "
    "here, as -2 is taken), so the slug to show is the one read back.",
)
draft_id = draft["response"]["json"]["id"]
save(
    "posts",
    "slug-taken-draft-then-publish",
    editor.send("POST", f"/wp-json/wp/v2/posts/{draft_id}", json_body={"status": "publish"}),
    "Publishing that draft keeps the slug it was given.",
)
save(
    "posts",
    "slug-page-same-as-post",
    editor.send(
        "POST",
        "/wp-json/wp/v2/pages",
        json_body={"title": "Pricing guide page", "status": "publish", "slug": "pricing-guide"},
    ),
    "Pages and posts have separate slug spaces at the top level.",
)
save(
    "posts",
    "slug-unsafe-characters",
    editor.send(
        "POST",
        "/wp-json/wp/v2/posts",
        json_body={"title": "Odd slug", "status": "draft", "slug": "Café Prices & Fees!"},
    ),
    "WordPress cleans the slug: lower case, accents removed, punctuation dropped.",
)
save(
    "posts",
    "draft-no-slug",
    editor.send("POST", "/wp-json/wp/v2/posts", json_body={"title": "No slug asked for", "status": "draft"}),
    "A draft with no slug has slug '' and a generated_slug from the title.",
)

# modified_gmt.
post_id = first["response"]["json"]["id"]
save(
    "posts",
    "modified-read-before",
    editor.send(
        "GET",
        f"/wp-json/wp/v2/posts/{post_id}?context=edit&_fields=id,modified,modified_gmt,status,link,slug",
    ),
    "Reading modified_gmt before anyone edits the post.",
)
time.sleep(2)
wp("post", "update", str(post_id), "--post_content=Changed in WordPress.")
save(
    "posts",
    "modified-read-after-wordpress-edit",
    editor.send(
        "GET",
        f"/wp-json/wp/v2/posts/{post_id}?context=edit&_fields=id,modified,modified_gmt,status,link,slug",
    ),
    "After an edit in WordPress, modified_gmt is later. This is the conflict signal.",
)
time.sleep(2)
save(
    "posts",
    "update-returns-modified",
    editor.send("POST", f"/wp-json/wp/v2/posts/{post_id}", json_body={"content": "Updated over REST."}),
    "Our own update returns the new modified_gmt in its response, so no extra read is needed.",
)
time.sleep(2)
save(
    "posts",
    "update-same-content-still-bumps-modified",
    editor.send("POST", f"/wp-json/wp/v2/posts/{post_id}", json_body={"content": "Updated over REST."}),
    "Sending identical content still moves modified_gmt on.",
)
save(
    "posts",
    "update-live-post",
    editor.send("POST", f"/wp-json/wp/v2/posts/{post_id}", json_body={"title": "Pricing guide (updated)"}),
    "Updating a published post changes the live page at once; status stays publish.",
)
save(
    "posts",
    "revisions-after-updates",
    editor.send("GET", f"/wp-json/wp/v2/posts/{post_id}/revisions?_fields=id,date_gmt,modified_gmt,title"),
    "WordPress keeps a revision for each content change, so an overwrite can be undone there.",
)

# Trash and delete.
gone = save(
    "posts",
    "create-for-trash",
    editor.send("POST", "/wp-json/wp/v2/posts", json_body={"title": "To be trashed", "status": "publish"}),
    "A post we'll trash.",
)
gone_id = gone["response"]["json"]["id"]
save(
    "posts",
    "trash",
    editor.send("DELETE", f"/wp-json/wp/v2/posts/{gone_id}"),
    "DELETE without force moves the post to the trash.",
)
save(
    "posts",
    "read-trashed",
    editor.send("GET", f"/wp-json/wp/v2/posts/{gone_id}?context=edit&_fields=id,status,modified_gmt,link"),
    "A trashed post still reads with context=edit, with status trash.",
)
save(
    "posts",
    "update-trashed",
    editor.send("POST", f"/wp-json/wp/v2/posts/{gone_id}", json_body={"content": "Sent after trashing."}),
    "Updating a trashed post succeeds and leaves it in the trash. Check status before "
    "updating, or the send is invisible.",
)
save(
    "posts",
    "trash-again",
    editor.send("DELETE", f"/wp-json/wp/v2/posts/{gone_id}"),
    "Trashing a post that's already in the trash: 410.",
)
save(
    "posts",
    "delete-for-good",
    editor.send("DELETE", f"/wp-json/wp/v2/posts/{gone_id}?force=true"),
    "force=true deletes it for good.",
)
save(
    "posts",
    "read-deleted",
    editor.send("GET", f"/wp-json/wp/v2/posts/{gone_id}?context=edit"),
    "A deleted post: 404 rest_post_invalid_id.",
)
save(
    "posts",
    "update-deleted",
    editor.send("POST", f"/wp-json/wp/v2/posts/{gone_id}", json_body={"content": "Sent after deleting."}),
    "Updating a deleted post: 404 rest_post_invalid_id.",
)
save(
    "posts",
    "find-by-slug-any-status",
    editor.send(
        "GET",
        "/wp-json/wp/v2/posts?slug=pricing-guide&status=any&context=edit&_fields=id,slug,status,author,date_gmt",
    ),
    "Finding a post by slug across statuses, as a retry would to adopt a post it made.",
)
editor.send(
    "POST",
    "/wp-json/wp/v2/posts",
    json_body={"title": "Retry draft", "status": "draft", "slug": "retry-draft"},
)
save(
    "posts",
    "find-draft-by-slug-any-status",
    editor.send(
        "GET",
        "/wp-json/wp/v2/posts?slug=retry-draft&status=any&context=edit&_fields=id,slug,status,author,date_gmt",
    ),
    "The same lookup finds a draft too.",
)
save(
    "posts",
    "list-past-last-page",
    editor.send("GET", "/wp-json/wp/v2/posts?per_page=100&page=9"),
    "Past the last page of posts is a 400 rest_post_invalid_page_number.",
)

# What the block types themselves allow inside a list item, a table cell and a
# quote, from WordPress's block registry.
RULES = """
$r = WP_Block_Type_Registry::get_instance();
$li = $r->get_registered('core/list-item');
$table = $r->get_registered('core/table');
$quote = $r->get_registered('core/quote');
echo json_encode([
    'list-item' => ['allowed_inner_blocks' => $li->allowed_blocks, 'content' => $li->attributes['content']],
    'table-cell' => ['content' => $table->attributes['body']['query']['cells']['query']['content']],
    'quote' => ['allowed_inner_blocks' => $quote->allowed_blocks],
]);
"""
(OUT / "blocks" / "block-rules.json").write_text(
    json.dumps(
        {
            "name": "block-rules",
            "kind": "wp-cli",
            "note": "From WordPress's block registry. A list item holds rich text (inline only) and "
            "nested lists; a table cell holds rich text only; a quote takes any block "
            "(allowed_inner_blocks null).",
            "rules": json.loads(wp("eval", RULES)),
        },
        indent=2,
    )
    + "\n"
)
