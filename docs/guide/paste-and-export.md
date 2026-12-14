---
title: Paste and export
description: Bring a draft in from a word processor and take it out as rich text, Markdown, HTML or Word.
---

## Paste in

Copy from a word processor or a web page and paste into the draft. OpenOptimize
keeps what a draft can hold and drops the styling:

- **Kept:** headings, bold, italic, links, lists (including Word's numbered and
  nested lists), tables and pictures.
- **Dropped:** fonts, colours, sizes and spacing, and blank paragraphs used
  only for spacing.
- A picture that points at a file on your own computer is left out, because
  nobody else could see it.

Check the result before you rely on it, especially lists and tables from
documents with unusual styling.

## Copy draft

Choose the download button at the top of the page, then **Copy draft**. The
whole draft goes on your clipboard as rich text, so pasting into a word
processor or a CMS keeps headings, lists and links. Pasting into a plain-text
box gives plain text.

## Download a file

The same menu has three downloads, named after the keyword:

| Choice | File | Good for |
| --- | --- | --- |
| **Download Markdown** | `.md` | Static sites and developers. |
| **Download HTML** | `.html` | Pasting into a CMS's code view. |
| **Download Word** | `.docx` | Editors and clients who work in Word. |

Word files are made in your browser, so nothing is sent to the server. Tables
keep a repeating header row. A picture is placed in the file when the browser
can read it and Word can hold its format (PNG, JPEG, GIF or BMP). Otherwise
the file holds a link to it.

If an export fails, the menu says so. Try again.

Next: [Share a draft](share.md).
