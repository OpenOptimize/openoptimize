# 0054: Page properties

**Status:** accepted (2026-12-20). Refs #246. Extends [0029](0029-seo-title-and-description.md); the screens
come in #247 and #248, the exports in #249.

## Context

A draft carries two page fields today, the SEO title and the meta description
(0029). Exports and publishing to WordPress (#77) need more: a slug, a
featured image with its alt text, and an excerpt. Several things had to be
settled before any screen: where each kind of page data lives, how it is saved
and who may change it, what the score reads, and how it reaches the API.

## Decision

- **Four kinds of data, four homes, each written by one thing.**
  - What the page should say, wherever it goes (SEO title, meta description,
    slug, excerpt, featured image and its alt text, later canonical and social
    text): **columns on the draft**, written by the writer, the API and the
    add-on.
  - What one WordPress site needs (post type, categories, tags, author,
    status, date): on the **publication** for that brief and connection
    (#77). Term and user ids mean nothing outside one site.
  - What was actually sent: on the publish attempt (#77).
  - What is live: on the page read back from the site (the sites work).
  Content properties are not on a publication because a publication exists per
  connection, so staging and live would each need their own slug and a writer
  could not set one before a site was connected. They are not on the page
  because a page is observed from outside, and a new article has none yet.
  WordPress publishing then adds tables and columns and never moves data.
- **`Draft` gains `slug`, `excerpt`, `featured_mode`, `featured_upload` and
  `featured_alt`.** `featured_mode` is `first` (the first image in the draft,
  the default), `none` or `chosen`; a database check keeps it to those.
  `featured_upload` is a nullable key to an upload of the same brief, and goes
  with `chosen` only.
- **They save with the draft.** A property is saved by the same `PUT` as the
  doc, in the same revision, under the same locks and with the same conflict
  answer as the SEO title: one save, one conflict path. A save that leaves out
  `slug`, `properties`, or any key inside `properties` or `properties.featured`
  keeps what is stored; an empty string clears. A property change moves the
  revision, so it counts as "edited since done" (0052) with no new rule.
  Nothing new takes a lock, so the order in 0038 is unchanged: a save locks the
  brief, the link and the draft, and reads the upload it names without a lock
  (uploads are only removed with their brief).
- **Who may change them.** Anyone who may save the draft: owners, admins and
  members, a guest on a brief they are assigned, an API token's maker, and a
  share link that can edit. Viewers and view-only links read them and are
  refused a save, as for the text. Canonical and social text, when they come,
  are the exception: writers read but do not change canonical (0051 and the
  design note).
- **The slug is checked on save.** Lower case letters, digits and single
  hyphens between them, at most 200 characters, empty meaning "none yet". A
  letter or digit in any script is allowed and is kept as typed, because
  WordPress allows non-Latin slugs and they are encoded only on the wire. A bad
  slug is refused with 400 and a message that names the slug. The default is
  empty, with the keyword's slug offered as a placeholder in the screens, so a
  filled-in value is always a decision someone made.
- **Excerpt and alt text** are plain text, at most 1,000 and 300 characters.
  The excerpt is empty by default and never copied from the meta description;
  a per-site setting that does so applies at send time (#77).
- **The featured image is one of the brief's own uploads.** Choosing an image
  of another brief, or one that does not exist, is refused. `image` is accepted
  only with `chosen`, and `chosen` needs one; going back to `first` or `none`
  lets go of the key (the upload stays, since the text may show it). Deleting
  the chosen upload puts the draft back to `first` in the same cascade (a
  custom `on_delete`), so a draft never holds a chosen image that is gone. A
  brief delete lets go of the key first, with the draft's lock held, so the
  cascade writes nothing out of order. A workspace delete removes drafts before
  uploads for the same reason.
- **The API shows the image worked out.** `GET` and `PUT` draft return `slug`
  and `properties`: `{excerpt, featured: {mode, image, alt, resolved}}`.
  `resolved` is read-only and says what `first` or `chosen` comes to, as `{id,
  url, alt}`: the first image in document order, the chosen upload, or null for
  `none` or a draft with no image. `id` is null for an image from another site.
  The alt text falls back to the image's own description in the draft when the
  writer has not set one. The additions are fields only (0033); the same names
  carry canonical and social text later without a version change.
- **A writer's copy can show the chosen image.** For a share link, the images a
  writer's copy carries include the chosen featured image, though no text
  shows it (0041).
- **Duplicate copies them.** The copy gets the slug, excerpt, mode and alt
  text. A chosen image is copied into the new brief as the copy's own upload,
  as images in a copied document are, since images belong to one brief.
  Publications are never copied.
- **The workspace export and delete lists** carry the new columns (0040): the
  export writes every draft column, and the delete removes drafts before the
  uploads they point at.
- **Exports carry them, outside the text.** Never a publishing choice, and Copy still copies the draft alone.
  An empty field is left out. The names are fixed here so nobody guesses:
  - *Markdown front matter*, after `title` and `description`: `slug`, `excerpt`, `image` (the featured image's
    address outside the app, 0041) and `image_alt`. Later: `canonical`, `social_title`, `social_description` and
    `social_image`.
  - *HTML head*: `og:title`, `og:description` and `og:image` (falling back to the SEO title, meta description and
    featured image until social fields exist), `og:url` when the brief has a site and a slug, and
    `<meta name="openoptimize:slug">` and `<meta name="openoptimize:excerpt">`, since HTML has no standard tag for
    them.
  - *Word*: the title and description stay in the core properties; `slug`, `excerpt`, `image` and `image_alt` are
    custom document properties, under the same names as the front matter.
  - The featured image and its alt are worked out in the browser from the draft as it stands, as the Properties
    pane shows them (0061), so an export matches the screen. An address that would run as code is left out.
- **The score does not read them.** Neither the scorer nor AI search advice is
  given the slug, excerpt or image, and the slug is not scored: it would nearly
  always pass, since it comes from the keyword, and would only add a scorer
  version change. A test checks that the scorer's input is the same with and
  without them.

## Consequences

- WordPress publishing, exports and the Google Docs add-on read one place for
  what a page says, whichever site it goes to.
- A slug or image change is a draft save, so it shows as an edit after done and
  can hit a revision conflict like any other edit.
- The properties are a new column group on `drafts`. An install upgrades with
  one migration, and every existing draft starts with an empty slug and
  excerpt and the first image.
- Canonical and social text will add columns to the draft and keys to
  `properties`, not a new store.
