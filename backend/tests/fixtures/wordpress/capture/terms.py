"""Terms: listing with paging, and creating tags and categories by role."""

from wpcapture import Client, app_password, basic, save, wp


def term(taxonomy: str, name: str) -> str:
    found = wp("term", "list", taxonomy, f"--name={name}", "--field=term_id")
    return found or wp("term", "create", taxonomy, name, "--porcelain")


categories = {
    name: term("category", name) for name in ("Guides", "News", "Reviews", "Tutorials", "Case studies")
}
for name in ("seo", "content", "wordpress", "keywords", "briefs"):
    term("post_tag", name)

editor = Client(basic("editor", app_password("editor")))
save(
    "terms",
    "categories-page-1",
    editor.send(
        "GET", "/wp-json/wp/v2/categories?per_page=2&page=1&orderby=name&_fields=id,name,slug,parent,count"
    ),
    "X-WP-Total and X-WP-TotalPages give the paging; per_page is at most 100.",
)
save(
    "terms",
    "categories-page-3",
    editor.send(
        "GET", "/wp-json/wp/v2/categories?per_page=2&page=3&orderby=name&_fields=id,name,slug,parent,count"
    ),
    "The last page.",
)
save(
    "terms",
    "categories-past-last-page",
    editor.send("GET", "/wp-json/wp/v2/categories?per_page=2&page=9"),
    "Past the last page of terms is a 200 with an empty list (posts answer 400 instead).",
)
save(
    "terms",
    "categories-per-page-over-100",
    editor.send("GET", "/wp-json/wp/v2/categories?per_page=101"),
    "per_page above 100 is refused.",
)
save(
    "terms",
    "tags-page-1",
    editor.send("GET", "/wp-json/wp/v2/tags?per_page=100&page=1&_fields=id,name,slug,count"),
    "Tags list the same way.",
)
save(
    "terms",
    "tags-search",
    editor.send("GET", "/wp-json/wp/v2/tags?search=key&_fields=id,name,slug"),
    "search matches part of the name, for a type-ahead picker.",
)

for role in ("administrator", "editor", "author", "contributor"):
    user = "admin" if role == "administrator" else role
    client = Client(basic(user, app_password(user)))
    save(
        "terms",
        f"create-tag-as-{role}",
        client.send("POST", "/wp-json/wp/v2/tags", json_body={"name": f"made by {role}"}),
        f"Creating a tag as {role}. Anyone who can assign tags (edit_posts) can create one.",
    )
    save(
        "terms",
        f"create-category-as-{role}",
        client.send("POST", "/wp-json/wp/v2/categories", json_body={"name": f"Made by {role}"}),
        f"Creating a category as {role}. Needs manage_categories: Editor and Administrator.",
    )

save(
    "terms",
    "create-tag-that-exists",
    editor.send("POST", "/wp-json/wp/v2/tags", json_body={"name": "SEO"}),
    "A tag whose name already exists (any case): 400 term_exists, with the existing "
    "term's id in data.term_id.",
)
save(
    "terms",
    "create-category-child",
    editor.send(
        "POST",
        "/wp-json/wp/v2/categories",
        json_body={"name": "Local SEO", "parent": int(categories["Guides"])},
    ),
    "A child category: parent is the parent category's id.",
)
