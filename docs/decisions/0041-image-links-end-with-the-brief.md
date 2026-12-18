# 0041: Image links end with their brief or share link

**Status:** accepted (2026-12-18), revised twice on 2026-12-19 after review. Replaces the "served to anyone who has its
address" and "stores an upload by its path" parts of
[decision 0023](0023-images-in-a-draft.md).

## Context

Decision 0023 made an uploaded image's address its own proof of access:
`/api/uploads/<id>` worked for anyone, with no session, forever. It was also
sent as `public, max-age=31536000, immutable`, so a proxy or CDN in front of an
install could keep serving it for a year. A writer whose share link was
revoked, or a member who was removed, could still load every image whose
address they had seen.

On 17 December 2026 the maintainer chose the model of images in a shared
Google Doc: long-lived, unguessable addresses tied to the brief, which stop
working when the brief is deleted or unshared. Copying a draft into a CMS must
keep working with no plugin, including for a brief that was never shared.

On 18 December the maintainer settled what "unshared" means: **per link**.
Revoking one share link ends the images seen through that link, and nothing
else.

## Decision

An image has three addresses. The draft still stores the first, so a stored
draft does not change and survives a change of domain.

| Address | Who | Ends when |
|---|---|---|
| `/api/uploads/<id>` | A member, with a session in the image's workspace | the brief is deleted, or the member is removed |
| `/api/shared/<token>/uploads/<id>` | Anyone holding a live share link, for that link's own brief only | the link is revoked, or the brief is deleted |
| `/api/uploads/<id>/<key>` | Anyone, with no session: what a member's copy or export carries | the brief is deleted |
| `/api/uploads/<id>/<link id>/<link key>` | Anyone, with no session: what a writer's copy or export carries | the link is revoked, or the brief is deleted |

- **Each image has its own key**, a random 192-bit value kept in the `Upload`
  row. It is not derived from the install's secret, so a restore from one
  database dump keeps every address working, as 0023 wanted. The key is
  compared in constant time, and a wrong key answers as a missing image does.
  Only the key is read until it matches, so a wrong key never loads the
  image's bytes.
- **A writer's copy never carries the link's token.** A token in a published
  page would give every reader the writer's access to the draft. Instead each
  link gets its own key for each image: an HMAC-SHA256 of the link's id, keyed
  with the image's own key. Only the server, which holds the image key, can
  make one. The address names the link, and the server checks that the link
  is live, belongs to the image's brief and workspace, and that the key
  matches, before it counts the link's image budget and reads the image. So
  revoking a link ends what its writer copied out, and nothing else. Giving
  writers the member's key address was considered and not chosen: revoking
  the link would not end it, against the per-link rule.
- **A draft never keeps a key or a token.** An image from this install, with
  a key, a writer's link key or a share-link address, is saved as
  `/api/uploads/<id>`, however it got in: an HTML paste, **Add image**, or a
  direct API save. The editor does this when the image goes in, and the server
  does it again on every draft and writer's-brief save, for addresses with no
  host, the request's host, or a host in `DJANGO_ALLOWED_HOSTS`. A copy from
  one brief pasted into another therefore carries no key or token that a later
  reader could use. Images from other sites are kept as they are. A full
  address from this install already in a draft from before this change is read
  as the same upload, so it loads and exports as one.
- **An id is read with or without hyphens**, as the API takes it, by the
  redactor, the server's address handling and the editor alike.
- **A share link lists only the images its brief shows.** The shared brief's
  `images` holds a writer's key address for each upload the draft or the
  writer's brief holds now, not every upload the brief ever had. An image
  taken out of the draft, or never put in, is not listed. Its bytes still load
  through the link for anyone who already has its id, as undo needs (0023).
- **Every read checks the brief's workspace too.** An image whose row and
  brief disagree on the workspace opens nowhere, as a share link whose rows
  disagree opens nothing.
- **Keys are kept out of logs.** The log redactor that hides share tokens also
  hides everything after `/api/uploads/<id>/`, in the app's own lines, in the
  web server's access log, and in the request lines of Django's development
  server, which now go through the same filtered handler.
- **The page loads an image from where its reader may see it.** The member's
  editor uses the stored path. On a share link the editor loads each upload
  through the link, so revoking the link stops the images too.
- **What leaves the app carries an address that works without a session.**
  Copy, Markdown, HTML, the Word link and a copy made with the keyboard use
  the image's key address when a member exports, and the link's key address
  when a writer exports through a share link. A writer's copies therefore stop
  loading when the link is revoked; a member's last until the brief is
  deleted. The brief's response lists the key address of each of its images
  for members, and the shared brief's response lists the link's key addresses
  for that link.
- **Images stop on delete, with a warning.** Deleting a brief deletes its
  images, and the delete confirmation says published pages that still link
  to them will break. The guide tells people to let their publishing tool copy
  images in. A grace period for images loaded from outside the app was
  considered and not chosen: it would need a record of outside loads and a
  clean-up job, and it would turn the install into an image host for
  published sites.
- **No shared cache keeps an image.** Every image is sent as
  `private, max-age=300`, with no `immutable`. A browser may keep it for five
  minutes; a proxy or CDN may not keep it at all.
- **Loading images through a link has its own request budget**,
  `OPENOPTIMIZE_SHARED_IMAGES_PER_LINK` (600 a minute by default), because a
  draft can hold many images and each is a request. Like the other link
  budgets from decision 0031, 0 turns it off.

## Consequences

- Images cached by a proxy or CDN under 1.1.0's year-long `public, immutable`
  header can still be served by that cache after this change, even once the
  brief is deleted, because the new header only reaches the cache on its next
  request to the install. Purge such a cache when upgrading. A browser that
  already holds an image under the old header can keep showing it from its own
  cache; nothing on the server can end that.

- Addresses copied out of 1.1.0 (`/api/uploads/<id>` with no key) stop
  loading wherever they were pasted, unless the person opening them is signed
  in to the install. Keeping them open would have kept the hole open for every
  image uploaded before this change.
- An image pasted from one brief's draft into another's keeps working for
  members, but a share link for the second brief does not show it, and a
  member's export carries its in-app address, which needs a session.
- A member who is removed keeps any key address they copied before removal,
  until the brief is deleted. That is the same as a copy of the image itself.
- Anyone given a key address can see that image without signing in, until the
  brief is deleted. There is no way yet to end one image's key without
  deleting the brief.
