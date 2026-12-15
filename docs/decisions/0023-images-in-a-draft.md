# 0023: Images in a draft

**Status:** accepted (2026-12-15)

## Context

An image could only be added by typing its address, and nothing about it could
be changed afterwards. Writers need to upload images and manage them. That
makes files a new thing the server takes in, stores and hands out, and each of
those needed a choice.

## Decision

- **Uploads are kept in Postgres**, in the `Upload` row itself. Postgres is
  the only datastore, so one database dump holds a whole install and an image
  cannot go missing on a restore or a move. The other option, a mounted
  folder, keeps the database smaller but gives every self-hoster a second
  thing to mount and back up in step. Moving to a folder later is a
  migration, not a redesign.
- **An upload belongs to one brief and its workspace.** Deleting the brief
  deletes its uploads. A signed-in member uploads to a brief in their
  workspace; a share link that can write uploads to its own brief and no
  other; a view-only link cannot upload.
- **The type is decided from the file's bytes**, never from its name or the
  type the browser states. PNG, JPEG, GIF and WebP are taken. SVG is not: it
  can carry script.
- **An image is served to anyone who has its address**, at
  `/api/uploads/<id>`, with no session. A draft is read on a share link and
  its exports are opened in other tools, where there is no session to check.
  The id is a random UUID, so the address is the proof of access, as a share
  link's token is. To take an image back, delete it or its brief.
- **A served image cannot run as a page.** It goes out as the type its bytes
  gave, with `X-Content-Type-Options: nosniff`, a `Content-Security-Policy`
  of `default-src 'none'; sandbox`, and `Content-Disposition: inline`.
- **Two limits, both the install owner's to change.** One image may be up to
  `OPENOPTIMIZE_MAX_UPLOAD_MB` (default 10), and one brief's images may add up
  to `OPENOPTIMIZE_MAX_UPLOADS_MB_PER_BRIEF` (default 250). The first is said
  in the editor wherever an image is added. The second stops a share link
  being used to fill the database.
- **The draft stores an upload by its path** (`/api/uploads/<id>`), so it
  survives a change of domain. Anything that leaves the app (copy, Markdown,
  HTML, a Word link) carries the full address. The Word export puts the
  picture itself in the file where Word can hold the type.
- **A pasted image file is uploaded; a pasted article keeps its images where
  they are.** Nothing is fetched from another site: that would be a second
  way to make the server request addresses a stranger chose. The image can be
  replaced with an upload from its controls.
- **Description, caption, size and alignment are attributes of the image.**
  Size is a share of the text width (10 to 100), so it holds on any screen and
  in any export. An image with a caption is written as a `<figure>` with a
  `<figcaption>`; one without is a plain `<img>`. Size and alignment go out as
  inline styles and `data-` attributes, so a paste elsewhere keeps them and
  the editor reads its own output back.
- **A caption is not read by the scorer**, and neither is a description. The
  brief builder does not read a ranking page's captions, so counting a
  draft's would compare unlike things. The image itself still counts once.
- **An image with no description is flagged in the editor.** It is a prompt,
  not a rule: a decorative image is right to have none.

## Consequences

- Backups stay one step. A database with many large images grows and dumps
  more slowly; the per-brief limit bounds it.
- Anyone given an image's address can see that image, without signing in.
- An exported draft's uploaded images load from this install. If the install
  is private or moves, those addresses stop working where the export was
  pasted. Publishing tools usually copy images in; where they do not, upload
  the image there.
- An image taken out of a draft stays stored until its brief is deleted, so
  undo and old exports keep working. There is no library of a brief's images
  and no clean-up of unused ones yet.
- The server checks the first bytes of a file, not that the whole file is a
  sound image, and keeps the file as sent, including any metadata a camera
  wrote into it (such as where a photo was taken). Re-encoding uploads would
  fix both and needs an image library.
