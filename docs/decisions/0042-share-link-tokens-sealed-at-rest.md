# 0042: Share link tokens are sealed at rest

**Status:** accepted (2026-12-18). Supersedes the "stored readable" part of
the share links point in [0006](0006-backend-dependencies.md).

## Context

A share link opens one brief, and lets its holder write the draft, without
an account. Its token was stored readable so the owner could copy the link
again from the Links screen. A copy of the database, such as a leaked backup,
therefore held a working read-and-write link to every shared brief in every
workspace. Invite and reset tokens were already stored only as a hash
([0020](0020-people-and-accounts.md)), but they are shown once. Share links
must stay copyable.

## Decision

- **Each link keeps two things, never the token itself.** `token_hash` is
  the SHA-256 of the token and finds the link when someone opens it, so a
  lookup never decrypts any row. `token_sealed` is the token encrypted with
  the link key, so the owner can copy the link again.
- **The link key comes from the environment.** It is `OPENOPTIMIZE_LINK_KEY`
  if set, otherwise `DJANGO_SECRET_KEY`. With neither set, that is the key
  generated on first start and kept in the data volume (`secret_key`), not in
  the database. The 32-byte encryption key is derived from it with HKDF-SHA256,
  and tokens are sealed with Fernet (AES-128-CBC with an HMAC-SHA256 check)
  from Python's `cryptography` package (Apache-2.0 or BSD-3-Clause; its
  `cffi` dependency is MIT-0 and `pycparser` BSD-3-Clause).
- **The lookup hash is not keyed.** A token is 192 random bits, so its
  SHA-256 cannot be worked back, as with invite and reset tokens. Leaving the
  key out of the hash means a link keeps opening whatever happens to the key.
- **If the key changes, links still open but cannot be copied again.** The
  Links screen shows **Can't copy** for a link sealed with an old key. Its
  holder's copy still works, and the owner can end it and make a new one to
  send again. Nothing breaks for writers. Setting the old key back makes the
  links copyable again.
- **The migration converts every existing link.** It seals and hashes each
  token with the key the server has when it runs, then drops the readable
  column. Links made before the upgrade keep working. Undoing the migration
  makes the tokens readable again, and refuses if a token was sealed with a
  different key.
- **Hashing only, and showing the link once, was not chosen.** It would
  remove copying a link again, which owners use to resend a link.

## Consequences

- The share links in a database copy made after this upgrade can no longer
  be read or opened on their own. A copy made before it, such as the backup
  the update steps ask for, holds the tokens readable, and the migration keeps
  those links working. Someone with both the database and the link key (the `.env` file
  or the data volume) can still read the tokens, so keep backups of the key
  apart from backups of the database.
- This protects the links only. A copy still holds the sessions of everyone
  signed in when it was made, and a live session works as that person,
  copying links included. For when a copy may have got out,
  `manage.py end_sessions` ends every session and `manage.py end_links` ends
  every share link in every workspace. A copy also holds the briefs, drafts and
  webhook signing secrets (sealed since
  [0043](0043-webhook-secrets-sealed-at-rest.md)). An owner's session that was
  used can also have made access tokens and invites that outlast it, so the
  install guide lists those to check.
- Changing the link key does not end links. If the key got out with a copy of
  the database, `end_links` is the way to stop the links anyone read from it.
- `end_links` locks each workspace's links in id order, as deleting a brief
  does, so the two cannot deadlock.
- An ended link's token is never sent again, so the server never unseals it.
- An unsealed token is sent only if it hashes to the row's own `token_hash`. A
  row holding another link's sealed copy (a bad repair or import) shows
  **Can't copy** instead of handing out that link, and undoing the migration
  stops at such a row rather than writing the wrong token back.
- `end_sessions` also ends unused password reset links: a used session could
  have made one and kept it past recovery.
- Keeping `OPENOPTIMIZE_LINK_KEY` separate lets an install change
  `DJANGO_SECRET_KEY` (which signs everyone out) without losing the ability
  to copy links. Moving from one to the other needs the old value as
  `OPENOPTIMIZE_LINK_KEY`.
- There is no key rotation tool. Rotating means accepting **Can't copy** on
  older links until they are ended and remade.
