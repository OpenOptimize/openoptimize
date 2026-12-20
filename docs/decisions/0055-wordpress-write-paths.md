# 0055: What WordPress and its SEO plugins accept over REST

**Status:** accepted (2026-12-20). The spike for WordPress publishing
(issue #260, design #77). Nothing here ships; the build issues (#251,
#261–#266) rely on it.

## Context

Publishing a draft to WordPress (#77) sends block markup, uploads images,
sets terms and writes the SEO title and meta description through whichever
SEO plugin the site runs. The design guessed at several of these. Before
anyone builds on a guess, each was tried against a real WordPress and the
requests and responses kept as fixtures.

**Tested:** WordPress 7.2 on Apache, single site (image
`wordpress:7.2.0-php8.3-apache`, PHP 8.3, MariaDB 11.8, WP-CLI 3.0.1, all
pinned in the fixtures' `compose.yaml`), Yoast SEO 29.1, Rank Math 1.0.285,
All in One SEO 5.0.7, SEOPress 10.5.2 and The SEO Framework 5.2.3, all free
versions (each `summary.json` records the version). None needed a paid
licence for what's tested here. Authenticated requests used an application
password made on the throwaway install; discovery was anonymous, and the
Authorise screen was driven with a logged-in browser session.

The fixtures are in `backend/tests/fixtures/wordpress/captured/`, one file per
exchange, with passwords, cookies, nonces and the site address replaced by
placeholders. `backend/tests/test_wordpress_fixtures.py` replays them with no
network and checks the main claims below against them. The README beside them
rebuilds everything with one script, plus one manual check in the block
editor.

Each finding is what this setup showed. Where a case wasn't tried, it says so.

## Decision

### Connecting

| What | Confirmed |
|---|---|
| Finding the REST root | The home page's `Link` header names it: `<…/wp-json/>; rel="https://api.w.org/"`. With plain permalinks it's `<…/index.php?rest_route=/>`, and `/wp-json/` returns the home page as HTML with a 200, so check for JSON. `?rest_route=/` works either way. Ask for the root with `_fields` (name, url, timezone_string, namespaces, authentication): the full root lists every route and is large. |
| Authorise application screen | Advertised in the root under `authentication.application-passwords.endpoints.authorization`. Approving sends a 302 to the return address with `site_url`, `user_login` and `password` added to its query string. A `state` value already there survives. Rejecting with no `reject_url` given sends the person to the return address with `success=false` and no password. Logged out, the screen sends the person to log in first. An `app_id` that isn't a UUID is refused. |
| An http return address | Refused on a production-type install (`invalid_redirect_scheme`), except for `127.0.0.1` and `[::1]`; `localhost` is refused. Allowed when WordPress's environment type is `local` (`staging` and `development` weren't tried). On a `local` install the http addresses tried were all accepted. WordPress treats a site as production unless it's set otherwise, so on a typical live site a self-hosted OpenOptimize on plain http can use the Authorise screen only if the browser reaches it at `127.0.0.1` or `[::1]`; otherwise it needs the paste fallback. |
| Logging in | `Authorization: Basic` with the user name and application password. Over plain http on a production-type install, WordPress ignores application passwords altogether. |
| `users/me?context=edit` | Gives `roles` and a `capabilities` map. The ones that matter: `publish_posts`, `edit_others_posts`, `upload_files`, `manage_categories`, `edit_pages`, `publish_pages`. Administrator and Editor have all of them; Author has `publish_posts` and `upload_files`; Contributor has neither. |
| Post types | `/wp/v2/types?context=edit` lists the types with their `rest_base`. |

### Content: every draft node

Every node the editor's schema can hold has core block markup that WordPress
7.2's block editor accepts with no "invalid block" warning. The exact markup
is in `captured/blocks/markup.json`. Each entry was parsed in the editor and
saved back to exactly the same text, and a post holding all of them opened
with 46 blocks and no warnings.

| Draft node | Block |
|---|---|
| Paragraph, hard break | `core/paragraph`; a break is `<br>` |
| Bold, italic, strike, inline code, link | `<strong>`, `<em>`, `<s>`, `<code>`, `<a href>` inside the block's text |
| Highlight, underline | `<mark>`, `<u>`, kept as written and valid |
| Headings 1–6 | `core/heading`, class `wp-block-heading`; level 2 has no attribute, the others `{"level":N}` |
| Bulleted and numbered lists, nested | `core/list` holding `core/list-item` blocks; a nested list goes inside the `<li>` after its text; numbered is `{"ordered":true}`, a start number goes in both the comment and `<ol start>` |
| Quote | `core/quote` holding paragraph blocks, or a paragraph and a list (tested); the block registry sets no limit of its own on what goes inside |
| Code block | `core/code`, text escaped, line breaks kept |
| Dividing line | `core/separator` |
| Table with a header row | `core/table`: `<figure class="wp-block-table"><table class="has-fixed-layout"><thead>…`. Header cells in the body use `<th scope="row">`; merged cells keep `colspan` |
| Image with alt, caption, size and alignment | `core/image` with `{"id":N,"sizeSlug":"full","linkDestination":"none"}`, `class="wp-image-N"` on the `<img>`, caption in `<figcaption class="wp-element-caption">`. A width is `"width":"50%"` in the comment, `is-resized` on the figure and `style="width:50%;height:auto"` on the `<img>`. Alignment is `"align":"left|center|right"` and an `alignX` class |
| Image from another site | Same block with no id and no `wp-image` class |

Near misses the editor flags as invalid: a table without its `<figure>`, and
an image with a pixel `width` attribute instead of the style.

**Gaps.** The draft lets a list item or a table cell hold more than WordPress
can. A list item may hold several paragraphs, images, code blocks or quotes.
WordPress's block registry (`captured/blocks/block-rules.json`) says a
`core/list-item` holds rich text (inline content only) and nested lists, and a
`core/table` cell holds rich text only. Line breaks (`<br>`) inside both are
valid, and a list item whose text is wrapped in one `<p>` was accepted too
(`markup.json` variants). The renderer (#261) has to flatten these: join
paragraphs with `<br>`, and move anything else in a list item to just after
the list. Images, code blocks or several paragraphs inside a list item or
table cell weren't tried in the editor, so the renderer should never emit them.

### Media

- Upload with the raw bytes as the body, `Content-Type` set to the image
  type and `Content-Disposition: attachment; filename="…"`. Without the
  disposition: 400 `rest_upload_no_content_disposition`. Text sent as `image/png`: 500
  `rest_upload_sideload_error`. A Contributor: 403.
- Alt text and caption can ride on the upload as `?alt_text=…&caption=…`,
  or be set after with `POST /wp/v2/media/<id>`. Both confirmed.
- The response gives `id`, `source_url` and the generated sizes. The block
  uses `wp-image-<id>`.
- **Size limits:** of the three limits tried, only the web server's request
  limit stopped an upload, with a 413 and an HTML page before WordPress runs.
  PHP's `post_max_size` and WordPress's `upload_size_limit` filter didn't
  stop a raw REST upload on this single site. Multisite and other web servers
  weren't tried. Read a 413 as "too big"; any other answer that isn't JSON
  means the request didn't reach the REST API as expected (a wrong address
  answers with the home page as HTML and a 200).

### Terms

- `/wp/v2/categories` and `/wp/v2/tags` page with `per_page` (at most 100) and
  `page`. `X-WP-Total` and `X-WP-TotalPages` give the count. Past the last
  page of categories is a 200 with an empty list (posts give a 400 instead).
  `search` matches part of a name.
- **Tags:** anyone who can write posts can make one, Contributors included.
- **Categories:** Editor and Administrator only (`manage_categories`). An
  Author or Contributor gets 403 `rest_cannot_create`.
- A tag name that already exists: 400 `term_exists` with the existing id in
  `data.term_id`, so use that id. (Tried for tags; categories use the same
  core code but weren't recorded.)

### Posts and pages

- **Statuses:** draft, pending, publish, private and future are plain
  `status` values when creating posts and pages. Changing status on update was
  tried for posts (draft to publish).
- **Scheduled:** `status: future` with `date` in the site's own time, or
  `date_gmt`. The root gives the site's time as `timezone_string` (Sydney
  here) and `gmt_offset`; `timezone_string` is empty on a site set to a fixed
  offset (as on the fresh install in `connect/rest-root`), so fall back to
  `gmt_offset`, or send `date_gmt`. Only a named time zone was tried for
  scheduling. A date already past publishes the
  post at once, and so does `future` with no date. Always send a date with
  `future` and check the status that comes back.
- **Roles:** an Author can publish their own posts but can't make pages. A
  Contributor can make drafts and pending posts; publishing is refused (403
  `rest_cannot_publish`). Private and future weren't tried for a Contributor.
- **Slugs:** WordPress makes a slug unique as soon as it's saved, drafts
  included: with `pricing-guide` taken by a published post, a new post asking
  for it comes back as `pricing-guide-2`, and a draft as `pricing-guide-3`. A
  top-level page could use a slug a post already had. `Café Prices & Fees!`
  became `cafe-prices-fees`. A draft sent with no slug has `slug: ""` and a
  `generated_slug`. Always store the slug read back.
- **`modified_gmt`:** moved forward on an edit made in WordPress and on each
  update we sent, even one with identical content (the edits were two seconds
  apart). Our update's own response carries the new value, so no extra read is
  needed. It is in whole seconds, so two changes in the same second can share
  a value: compare for "different", not just "later".
- **Revisions:** after the updates, the post's revisions list held earlier
  versions (restoring one wasn't tried).
- **Trash:** updating a trashed post succeeds and leaves it in the trash, so
  read the status before updating. Trashing twice is 410. A deleted post is
  404 `rest_post_invalid_id`, for reads and updates.
- **Finding a post a retry made:** `?slug=…&status=any&context=edit` found
  both a published post and a draft.

### SEO plugins

Each plugin was tried alone, on published posts, as an Editor and as an Author
on their own post. A write counts only if the page's `<head>` then showed the
new title and description to a logged-out visitor. "Create" means the fields
went in the request that made the post; "update" means a later request.

| Plugin | Detect over REST | Write the SEO title and description | Tested as |
|---|---|---|---|
| Yoast SEO 29.1 | `yoast/v1` in the root's namespaces; `yoast_head_json` on posts | Core post `meta`: `_yoast_wpseo_title`, `_yoast_wpseo_metadesc`, on create or update. **Needs Yoast 27.7 or later:** of the releases sampled (25.0 to 29.1), both fields appear in REST meta from 27.7 and not both before it; writes were tried on 29.1 only. Before 27.7, use the copy buttons. | Editor (create, update), Author (update) |
| Rank Math 1.0.285 | `rankmath/v1` namespace | `POST /rankmath/v1/updateMeta` with `objectType: "post"`, `objectID` and `meta: {rank_math_title, rank_math_description}`, after the post exists. Core `meta` is ignored. | Editor, Author (route); Editor (core meta, refused) |
| All in One SEO 5.0.7 | `aioseo/v1` namespace; `aioseo_meta_data` on posts | `aioseo_meta_data: {title, description}` on the core post request (create or update), or `POST /aioseo/v1/post` with `id`, `title`, `description`. Core `meta` is ignored. | Editor (field and route); Author (route) |
| SEOPress 10.5.2 | `seopress/v1` namespace; `_seopress_*` keys in post `meta` | Core post `meta`: `_seopress_titles_title`, `_seopress_titles_desc` (create or update), or `PUT /seopress/v1/posts/<id>/title-description-metas` with `title`, `description`. | Editor (meta and route); Author (meta) |
| The SEO Framework 5.2.3 | No REST namespace of its own. Its HTML comment in the page, or `/wp/v2/plugins` for an Administrator | **None.** Its meta keys aren't exposed in core `meta` and it adds no REST namespace. | Editor, Author (core meta, refused) |

Things that matter for the build:

- **A 200 proves nothing.** Every refused write above still answered 200,
  because WordPress drops `meta` keys it doesn't know. Read the value back
  from the response (`meta`, `aioseo_meta_data`) or with a follow-up read.
- **Rank Math needs its setup done.** While setting up the spike, a freshly
  activated Rank Math loaded nothing (no `rankmath/v1` routes, no output)
  until its setup wizard was skipped. That was seen but not recorded; the
  fixtures are all from after the skip. A site really using it will have done
  setup.
- **Detection:** an Editor can't list plugins (403 on `/wp/v2/plugins`), so
  detect from the root's namespaces, then the post fields. For an Editor, The
  SEO Framework shows only in the page's HTML; an Administrator can also see
  it in `/wp/v2/plugins`. Either way there's nothing to write to.
- **This changes the design.** It expected Yoast to need a helper plugin.
  Yoast 29.1 doesn't, and the sampled releases from 27.7 expose the same
  fields, so they should behave alike (not tested). Of the five, only The SEO Framework and older Yoast
  versions need the copy buttons the design already plans.

### Known faults

| Fault | What WordPress says | How to tell |
|---|---|---|
| The host strips the `Authorization` header (CGI/FastCGI). Simulated by unsetting the auth values PHP receives | `users/me`: 401 `rest_not_logged_in`. Creating a post: 401 `rest_cannot_create`. The root still answers 200 | Looks exactly like a wrong password: WordPress 7.2 answers both with `rest_not_logged_in`. A password fresh from the Authorise screen rules out a typo, so a 401 then points at the host, but doesn't prove it. |
| Application passwords switched off | Root's `authentication` is `[]`; the Authorise screen answers 501 "Application passwords are not available."; requests get 401 `rest_not_logged_in` | The empty `authentication` block, at connect time. Switched off for some roles only: the root still advertises it, and only the 401 shows. |
| REST blocked for logged-out visitors | Root answers 401 to a logged-out request, 200 with the password | Retry discovery with the password. With it, reading the user and creating a post both worked. |
| REST switched off for everyone | 403 (the code depends on the plugin) | None: nothing can be done over REST. |
| `Link` header removed | No `Link` on the home page | Try `/wp-json/`, then `/?rest_route=/`. |
| Site on plain http (production-type install) | Application passwords ignored; root's `authentication` is `[]` | Same signal as "switched off". |

### WordPress in tests

WordPress is GPL. It is run as a separate test service, from the official
image, only on a developer's machine (and later, if wanted, in its own CI
job). It is not in `compose.yaml`, not shipped, and no product code imports
or links to it; OpenOptimize only talks to it over HTTP, as it would to any
customer's site. Running it this way doesn't put GPL material in the product,
so the "no GPL" rule doesn't apply. The SEO plugins are the same. The main
test suite uses the recorded fixtures and needs neither.

The fixtures record WordPress's answers, not its code. The capture strips
`<style>` and `<script>` blocks from every HTML response and cuts long pages
short, so no WordPress stylesheet or script is committed.

## Consequences

- #261 (render) has exact markup to match for every node, and must flatten
  list items and table cells that hold more than one line.
- #262 (connect) can tell "switched off" and "http only" apart from a bad
  password at connect time, but can't prove a stripped header: a 401 right
  after the Authorise screen is the best hint. Against a production-type site,
  self-hosted installs on plain http can use the Authorise redirect only when
  reached at `127.0.0.1` or `[::1]`; otherwise they paste.
- #263 (send) writes SEO fields in the create or update request for Yoast
  (shown on 29.1, expected from 27.7), All in One SEO and SEOPress, and with one extra request for Rank
  Math. It must
  read every SEO field back, always send a date with a scheduled post, and
  store the slug and `modified_gmt` WordPress returns.
- #264 (updates) can compare `modified_gmt`, but must check for the trash
  status itself, because an update to a trashed post succeeds.
- Plugin behaviour moves between releases, as Yoast 27.7 shows. Re-run the
  spike (one script) before relying on it for new versions.
