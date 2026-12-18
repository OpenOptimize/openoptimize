# 0041: Image links end with their brief or share link

**Status:** accepted (2026-12-18). Replaces the "served to anyone who has its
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

- **Each image has its own key**, a random 192-bit value kept in the `Upload`
  row. It is not derived from the install's secret, so a restore from one
  database dump keeps every address working, as 0023 wanted. The key is
  compared in constant time, and a wrong key answers as a missing image does.
- **The page loads an image from where its reader may see it.** The member's
  editor uses the stored path. On a share link the editor loads each upload
  through the link, so revoking the link stops the images too.
- **What leaves the app carries an address that works without a session.**
  Copy, Markdown, HTML and the Word link use the image's key address when a
  member exports, and the link's own address when a writer exports through a
  share link. A writer's copies therefore stop loading when the link is
  revoked; a member's last until the brief is deleted. The brief's response
  lists the key address of each of its images, for members only.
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
