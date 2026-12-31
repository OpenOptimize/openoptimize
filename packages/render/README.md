# @openoptimize/render

Turns a stored draft (Tiptap JSON) into WordPress block markup, with no
browser. The server runs it under Node as a child process, the way it runs the
scorer: JSON in on standard input, JSON out on standard output. It has no
runtime dependencies, makes no network calls, and gives the same output for the
same input.

Why it is built this way: `docs/decisions/0066`. What WordPress accepts:
`docs/decisions/0055`.

## From Python

```python
from briefs import render

# 1. Before anything is sent: is there a title, and which images need uploading?
plan = render.images(draft.doc, brief, host)
# {"title": …, "uploads": ["<uuid>", …], "outside_images": ["https://…", …]}

# 2. Once every upload is in the media library:
post = render.wordpress(draft.doc, brief, host, media={upload_id: {"id": 8, "url": "https://…/a.png"}})
# {"title": …, "title_html": …, "content": …, "uploads": […], "outside_images": […], "left_out": {…}}
```

`host` is this install's host name, as for `uploads.kept_doc`. The wrapper runs
the draft through `kept_doc` first, so an image saved with a full address, a key
or a share link is read as the upload it is, and none of those is sent on from an
image, a link, a caption or the words. (Words are read a run at a time: an address
someone has cut up with formatting stays the words it is.) The brief is needed to
know its keys. A caller in a job with no request passes `""`: the
allowed hosts in the settings are then used.

Both raise `render.RenderError`, with a `code`, a message to show, and the
`uploads` it is about (`missing_uploads` only).

## The request

```ts
{ "op": "images", "doc": Doc, "hosts"?: string[] }
{ "op": "wordpress", "doc": Doc, "hosts"?: string[], "media": { "<upload id>": { "id": number, "url": string } } }
```

- `doc`: the draft as stored, with each upload at `/api/uploads/<uuid>`.
- `hosts`: this install's host names, as in Django's `ALLOWED_HOSTS`. The Python
  wrapper fills it in. An address on one of them that leads to an upload is that
  upload, however it is spelled. One that only names an upload inside another
  address, as an image proxy takes it, is left out.
- `media`: where each upload went. `id` is WordPress's media id, `url` its
  `source_url`. Extra entries are ignored.

## The answer

`wordpress`:

| Field | What it is |
|---|---|
| `title` | The draft's first heading as plain text, for showing and logging. It is not in `content`. |
| `title_html` | The same title escaped. **Send this one to WordPress**, which reads a title as HTML. |
| `content` | The block markup, for the post's `content`. Empty when the draft is only a title. |
| `uploads` | Ids of the uploads `content` uses, each once, in order. |
| `outside_images` | Addresses of images left on other sites, each once, in order. |
| `left_out` | `{ "images": string[], "links": string[] }`: addresses that could not go in. The words of a link stay. One of this install's images is given as `/api/uploads/<uuid>`. A broken address is given as written, so don't log these or show them to anyone who can't read the draft. |

`images` answers with `title`, `uploads` and `outside_images` only. It is made
by the same walk, so its list is exactly what `wordpress` will ask for. The
featured image is not in the draft's text, so it is not in either list.

A draft that can't be rendered still exits 0, with only an `error`:

```ts
{ "error": { "code": "no_title" | "missing_uploads" | "bad_request", "message": string, "uploads"?: string[] } }
```

| Code | When |
|---|---|
| `no_title` | The draft has no heading at its top level, or the first one is empty. |
| `missing_uploads` | The draft uses uploads that `media` does not have. `uploads` lists all of them. |
| `bad_request` | The request is not in the shape above. A fault in the caller. |

Anything else (input that isn't JSON, a crash) exits 1 with the reason on
standard error. There is never partial output.

## What becomes what

| Draft | WordPress |
|---|---|
| Paragraph | `core/paragraph`. An empty one is left out. |
| Heading 1 to 6 | `core/heading`. The first one is the title. |
| Bold, italic, underline, strike, highlight, code | `<strong>` `<em>` `<u>` `<s>` `<mark>` `<code>` |
| Link | `<a href>` and nothing else. See "Links and images". |
| Line break | `<br>` |
| Bulleted and numbered lists | `core/list` and `core/list-item`, nested to any depth, with the start number |
| Quote | `core/quote` holding blocks |
| Code block | `core/code`. The language is not carried: the block has nowhere for it. |
| Dividing line | `core/separator` |
| Table | `core/table`, with the header row, merged cells and cell alignment |
| Image | `core/image`, with its description, caption, size, alignment and title |

A WordPress list item holds text and nested lists, and a table cell holds text.
A draft allows more, so:

- paragraphs and headings in a list item or cell are joined with line breaks;
- in a list item, anything else moves to just after the whole list;
- in a cell, a list becomes one line per item, quotes and code become lines, and
  an image or a table moves to just after the table.

### Links and images

- A link that would run as code is dropped and its words are kept. The rule is
  the exports' own `safeLink`.
- A link to an upload points to the image in the media library when `media` has
  it. Otherwise it is dropped and its words are kept.
- An image is an upload, or on another site (`http` or `https`). One at any other address would not load, so it is left out.

### Text that means something to WordPress

The draft may have been written by anyone with a share link, and every node is
read as untrusted: an attribute that isn't a known value is ignored, and no
text or address from the draft goes into a block's comment. Text is escaped, so
HTML and block comments show as the words they are. Two more things are
escaped because WordPress acts on them in plain text:

- `[`, so `[gallery]` is words and not a shortcode;
- the slashes of an address that starts a paragraph or a line of code, so
  WordPress does not swap a lone one for an embed.

These look the same to a reader. If someone edits and saves the post in
WordPress, its editor may write `[` back as it does for text typed there.

## Tests

```bash
npm test --workspace @openoptimize/render
```

`test/cases.ts` holds a draft for each entry in the spike's
`backend/tests/fixtures/wordpress/captured/blocks/markup.json`; the output must
match that markup exactly. `test/untried.ts` holds what the spike did not try, checked
the same way for #261. `frontend/test/wordpress-render.test.ts` checks that
every node and mark in the editor's schema changes what comes out.
