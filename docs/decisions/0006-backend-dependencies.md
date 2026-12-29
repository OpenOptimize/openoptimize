# 0006: Backend framework choices, and the one LGPL dependency

**Status:** accepted (2026-12-12)

## Decision

- **Django Ninja** (MIT) for the HTTP API: typed request and response shapes
  with very little code. Session cookies and Django's CSRF protection for the
  app's own screens; no tokens in the first release (the public API is a later
  phase).
- **Share links** carry a random 192-bit token and need no account. The token
  is stored readable so an owner can copy a link again; it unlocks one brief
  and can be revoked. (Superseded: the token is now kept hashed and sealed,
  see [0042](0042-share-link-tokens-sealed-at-rest.md).)
- **No Django admin**, no template engine. The single-page app is the only
  screen; WhiteNoise (MIT) serves its built files.
- **Gunicorn** (MIT) as the web server in the container.
- **psycopg 3** as the Postgres driver. psycopg is **LGPL-3.0**. Django
  supports no other Postgres driver. We use it unmodified as a separately
  installed library, never copy its code into this repository, and do not link
  it into anything we distribute as our own work, which is the use the LGPL is
  written to allow in a permissively licensed project. This is the one
  exception to "MIT-compatible only" and it stays an exception: no other
  LGPL, GPL or AGPL dependency without a new decision record.

- **certifi** and **tqdm** arrive with other libraries (httpx, spaCy) and are
  **MPL-2.0**, a file-level licence. They are used unmodified, the same way,
  and are covered by the same rule: we never copy or change their files here.

- **html5lib** (MIT), with **six** (MIT) and **webencodings** (BSD), reads a page's HTML the way a browser does,
  so a page can be scored without opening it in the editor
  ([0112](0112-content-scores-of-live-pages.md)).

A licence check of every installed backend package on 2026-12-12 found only
MIT, BSD, Apache-2.0, ISC, PSF and the three named above.

## Consequences

- A container image we publish includes psycopg under its own licence, with
  its source available upstream. The image's licence notes must say so.
