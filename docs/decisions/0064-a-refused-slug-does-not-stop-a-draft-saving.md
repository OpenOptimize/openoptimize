# 0064: A refused slug does not stop the rest of a draft saving

**Status:** accepted (2026-12-21). Refs #301. Changes how a draft save answers a bad slug, which
[0054](0054-page-properties.md) had refused with a 400 for the whole save.

## Context

A draft save carries the slug. The editor and the server decide what a letter is with different Unicode tables, so a
letter added in a newer Unicode version is accepted by a current browser and refused by a backend whose Python is
older. The server answered 400 for the whole save, and the editor resent the same body for ever: the text, title and
description stopped saving, and nothing on the page said why.

## Decision

- **A slug the server refuses is dropped, and the rest of the save stands.** The draft keeps the slug it had, the
  save succeeds (a new revision, scored as usual), and the answer carries `slug_note`: the reason, in the words the
  400 used. `slug` in the answer is the slug the draft holds. `slug_note` is `null` when the slug was fine or not sent.
  This is an addition to the answer (0033). It is the same on the app, share-link and public API routes, so an API
  caller reads `slug_note` where it used to get a 400.
- **Only the slug is treated so.** An excerpt, alt text or image the server refuses is still a 400: those are
  chosen on screen from valid values, and a refusal there is a real fault. A save by someone who may not write is
  still a 403 that names the fields it carried.
- **Autosave does not resend a refused body.** A 400, 413 or 422 is the server reading the save and saying no, so the
  same body gets the same answer. The save shows "Not saved: " and the server's reason, keeps what was typed as
  unsaved (leaving still warns), and sends again on the next change. A network failure or a 5xx is still retried.
- **The editor shows `slug_note` under the slug field**, where its own note for a slug nothing can be made from
  goes, with "This slug was not saved, so the last saved slug stays." It clears when the slug is edited.

## Consequences

- A caller that sent a bad slug and relied on a 400 now gets a 200 and must read `slug_note`. The guide says so.
- A slug the browser takes and the server doesn't is visible and recoverable, and never costs the writer's text.
- Which characters a slug may hold, and the two Unicode versions, are unchanged.
