# 0024: Choices from the security review before 1.0

**Status:** accepted (2026-12-15)

## Context

Issue #64 asked for one deliberate pass over the parts that protect data
before anyone outside is pointed at an install. Most of it confirmed what was
there. Four things needed a choice.

## Decision

- **A page is fetched from the address that was checked.** The fetcher
  resolved a name, checked that every address was public, then let the HTTP
  client resolve the name again to connect. A name can be made to give a
  public address the first time and a private one the second. Now the name is
  resolved once and the request is sent to one of the checked addresses, with
  the name in the `Host` header and still required on the certificate. Each
  redirect is checked and pinned the same way. Addresses are tried IPv4 first,
  then the rest, so a host without IPv6 still connects.
- **Link tokens are kept out of the logs.** A share, invite or reset link is
  its own proof of access and the token is in the address. The web server's
  access log, and Django's own line for a refused request, held working
  tokens. Both now write `[redacted]` in place of the token, in the request
  and in the referring page. One function (`config/redact.py`) holds the list
  of addresses that carry a token: a new kind of link is added there.
- **A content security policy on every response** (`config/middleware.py`).
  Scripts and workers load from the install only, with no inline script, so
  text that reaches a page cannot run as code. Images load from anywhere,
  because a draft may show a picture kept on another site. Inline styles are
  allowed, because the editor sets sizes and alignment that way. Connections
  are allowed to any http(s) address, because the Word export reads a draft's
  pictures to embed them. Nothing may frame the app. An uploaded image keeps
  its own stricter policy.
- **An export never writes an address that would run as code.** A draft can
  be saved by anyone holding a share link that can write. The editor already
  blanks such a link when it shows the draft; the Markdown and Word exports
  read the stored draft directly, so they now leave the link out and keep the
  words. Only `http`, `https`, `mailto`, `tel` and relative addresses are
  written.

Left as they are, on purpose:

- **A share link has no expiry and outlives the person who made it.** It is
  revoked by hand. An expiry is a feature for later, not a fix.
- **A session lasts 30 days from sign-in.** Changing a password ends the
  person's other sessions; removing them ends all of them.
- **The first person to reach a new install becomes its owner.** Setup works
  once. Finish it before the address is public.
- **HTTPS, and the header that makes a browser insist on it, belong to the
  reverse proxy.** The app serves plain http and marks its cookies secure when
  told to (`OPENOPTIMIZE_SECURE_COOKIES`).

## Consequences

- A request to a site whose first address is down takes one connection
  timeout longer before the next address is tried.
- A script from a CDN, an inline script or an embedded frame will not work
  without changing the policy. That is the point; change it in one place.
- Someone reading the logs to debug a share link sees `[redacted]` and has to
  match by time and brief instead.
- `backend/tests/test_security.py` walks every route. A new route must need a
  session, the CSRF token and the workspace, or be added to its short list of
  open routes with the reason.
