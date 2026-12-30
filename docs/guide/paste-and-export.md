---
title: Paste and export
description: Import a published page, paste from a word processor, or take a draft out as rich text, Markdown, HTML or Word.
---

## Import a published page

Open a ready brief with an empty draft and choose **Import from URL**. Paste the
full address of the public page and choose **Import page**. OpenOptimize
brings in the main content, keeps headings, lists, tables, links and pictures,
and scores the saved draft against the brief. The page's SEO title, meta
description and slug come too, unless you have already filled them in. So do its
social title and description, when they differ from the page's own SEO title and
meta description. The dialog shows what it is doing while the page is read in the
background. If it can't read the page, it says why and you can choose **Try
again**.

![The Import a published page dialog with a Page URL field containing a sample web address and an Import page button.](./images/import-from-url.webp)

If OpenOptimize can't read the page directly, it tries the configured
page-fetch service. The import cache keeps results for 24 hours. If the
service returned an unreadable page, you can retry the direct read during
that time.

To score a page against a brief that already has a draft, [duplicate the
brief](manage-briefs.md#duplicate) and import into the copy. For a page of your own
site, **Optimise** in [Pages](site-pages.md#start-work-on-a-page) builds the brief and
imports the page in one go.

The draft is an editable copy. Pictures load from their original addresses.
If the page cannot be read, check that it opens without signing in. You can
also copy its content and paste it into the draft.

## Paste in

Copy from a word processor or a web page and paste into the draft. OpenOptimize
keeps what a draft can hold and drops the styling:

- **Kept:** headings, bold, italic, links, lists (including Word's numbered and
  nested lists), tables and pictures.
- **Dropped:** fonts, colours, sizes and spacing, and blank paragraphs used
  only for spacing.
- A picture that points at a file on your own computer is left out, because
  nobody else could see it.
- A picture in a pasted article stays where it is, on the site it came from.
  If that site removes it, it disappears from your draft. To keep your own
  copy, select it and choose **Replace**.

Pasting an image file on its own uploads it. See
[Images](write.md#images).

Check the result before you rely on it, especially lists and tables from
documents with unusual styling.

If what you paste starts with a table whose first cell or caption says
"Brief", OpenOptimize offers to move it to the
[instructions](share.md#instructions-for-the-writer), where it is not scored or
exported. It stays in the draft unless you choose **Move to instructions**.
If the instructions cannot be saved, the table stays in the draft and you
are told why.

Exports of the draft carry the draft only. The
[instructions](share.md#instructions-for-the-writer) are never in them. To take
the brief itself away, see
[Copy or download the brief](read-a-brief.md#copy-or-download-the-brief).

## Copy draft

Choose the download button at the top of the page, then **Copy draft**. The
whole draft goes on your clipboard as rich text, so pasting into a word
processor or a CMS keeps headings, lists and links. Pasting into a plain-text
box gives plain text.

![The Export menu open from the download button at the top of the editor, listing Copy draft, Download Markdown, Download HTML and Download Word.](./images/export-menu.webp)

## Download a file

The same menu has three downloads, named after the keyword:

| Choice | File | Good for |
| --- | --- | --- |
| **Download Markdown** | `.md` | Static sites and developers. |
| **Download HTML** | `.html` | A whole page, or the body for a CMS's code view. |
| **Download Word** | `.docx` | Editors and clients who work in Word. |

The downloads carry the SEO title and meta description when you have written
them: Markdown as `title` and `description` in front matter, HTML as the
page's `<title>` and description meta tag, and Word as the file's title and
description. **Copy draft** copies the draft alone.

They also carry the slug, excerpt and featured image, as the draft stands. One you
have not set is left out, and none of them is
ever written into the text, so pasting a file into a CMS never pastes a slug or
an excerpt into the page.

| Field | Markdown front matter | HTML head | Word |
| --- | --- | --- | --- |
| Title and description | `title`, `description` | `<title>`, `description` meta tag, and `og:title`, `og:description` | The file's title and description |
| Slug | `slug` | `<meta name="openoptimize:slug">`, and `og:url` when the brief has a site | Custom property `slug` |
| Excerpt | `excerpt` | `<meta name="openoptimize:excerpt">` | Custom property `excerpt` |
| Featured image | `image`, with its address outside the app | `og:image` | Custom property `image` |
| Featured image alt text | `image_alt` | | Custom property `image_alt` |
| Social title and description | `social_title`, `social_description` | `og:title`, `og:description` | Custom properties `social_title`, `social_description` |
| Social image | `social_image`, with its address outside the app | `og:image` | Custom property `social_image` |

The `og:` tags are what a shared link shows. They use the social fields where
you set them, and otherwise the SEO title, meta description and featured image.

HTML has no standard tags for a slug or an excerpt, so those two use names
OpenOptimize makes up. `og:url` is the site's address and the slug together, so
it is left out when the brief has no site or no slug. A canonical address, which
a later version adds, will use the name `canonical`.

Word files are made in your browser, so nothing is sent to the server. Tables
keep a repeating header row. A picture is placed in the file at its size and
alignment, with its caption under it, when the browser can read it and Word
can hold its format (PNG, JPEG, GIF or BMP). Otherwise the file holds a link
to it.

## Images in what you take out

Every export carries an image's description and caption. An uploaded image is
written with a long address on your install that works without signing in, so
it shows wherever you paste the draft for as long as that install can be
reached from there.

That address stops working when the brief is deleted. A draft copied through a
share link carries an address made for that link instead, which stops working
when the link is ended. It does not contain the link itself, so a published
page never gives readers a way into the draft. This holds for **Copy draft**,
the downloads, and for selecting text and copying it.

So a published page needs its own copy of each image. If the page goes to
WordPress, [send it from here](publish-to-wordpress.md): the images go into the
site's media library and stay there. For anything else, most publishing tools
copy images in when you paste. If yours does not, or your install is private,
upload the image there as well.

A link that would run as code instead of opening a page is left out of
Markdown and Word files. The words stay.

If an export fails, the menu says so. Try again.

Next: [Publish to WordPress](publish-to-wordpress.md).
