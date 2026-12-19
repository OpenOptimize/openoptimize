# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately through GitHub: open the **Security** tab of this
repository and choose **Report a vulnerability**. You will get a reply within
five working days. If the report is confirmed, we will agree a disclosure date
with you, fix it, and credit you in the release notes unless you prefer
otherwise.

## What is in scope

- The OpenOptimize application in this repository, run as documented.
- Anything that lets someone read or change briefs, drafts or settings they
  should not have access to, including through shared writer links.
- Server-side request forgery through the page fetcher, and unsafe handling of
  fetched page content.

## What the app does to protect an install

- Passwords are checked against Django's validators and stored hashed.
- Failed sign-ins are limited: five per email and twenty per address in 15
  minutes, then a wait. Behind a reverse proxy, set
  `OPENOPTIMIZE_TRUSTED_PROXIES` (see `.env.example`) so the limit sees each
  person's own address, and keep the app's port on `127.0.0.1` (the default
  for `OPENOPTIMIZE_BIND`).
  Forwarded addresses are believed only from the networks in
  `OPENOPTIMIZE_TRUSTED_PROXY_NETWORKS`. The reasoning is in
  [`docs/decisions/0014`](docs/decisions/0014-sign-in-attempt-limit.md).
- Shared writer links carry a 192-bit random token and can be revoked.
  The database keeps only a hash of the token and a copy encrypted with a key
  from the environment, so the links in a copy of the database made after
  the upgrade that added this cannot be read or opened without that key
  ([decision 0042](docs/decisions/0042-share-link-tokens-sealed-at-rest.md)).
  A copy made before it holds every token readable, and those links still
  work after the upgrade. Any copy is still sensitive: it holds the session
  of everyone signed in when it was made, and a session works as that person,
  Links screen included, until it ends. It also holds every brief and draft
  and the secrets that sign webhooks. A copy made after the update that sealed
  them holds them sealed with the link key
  ([decision 0044](docs/decisions/0044-webhook-secrets-sealed-at-rest.md));
  an older copy holds them readable. If the link key is lost or changed,
  webhooks have to be made again, or the old key set back. If a copy may have
  got out, `manage.py end_sessions` signs everyone out (and ends
  unused password reset links) and `manage.py end_links` ends every share
  link. Also end and remake webhooks, most of all if the copy was made before
  their secrets were sealed or the link key got out with it. Ending links
  matters too if the link key got out with the copy, since changing the key
  does not stop links already read. A session that was used may have made
  access tokens or invites, so check those as well; the install guide's backup
  section has the steps.
  Revoking waits for a save already under way, and nothing sent through the
  link after that is kept. Each link may make a limited number of requests a
  minute to the shared routes, and each address a limited number with links
  that do not work. The Google Docs sidebar
  may call them from Google's Apps Script sandbox only, and an install can
  narrow that to its own sidebar. See
  [decision 0031](docs/decisions/0031-shared-link-hardening.md).
- An uploaded image is accepted only if its own bytes are a PNG, JPEG, GIF or
  WebP, whatever it is named. The server decodes the image and strips camera
  EXIF fields such as location, capture date and device model before storing
  it. Embedded ICC colour profiles are kept and can include device details.
  The server serves the result as that type with `nosniff` and a sandboxing
  `Content-Security-Policy`, so it cannot run as a page. Anyone with an image's
  address can see it: the address holds a random id and is the proof of access,
  like a share link. See
  [decision 0023](docs/decisions/0023-images-in-a-draft.md).
- Two roles. Owners invite people, change roles, remove people and make
  password reset links; members cannot. A workspace always keeps at least one
  owner.
- Invite and reset links carry a 256-bit random token, work once, and expire
  (invites after 7 days, reset links after 24 hours). Only a hash of the token
  is stored. The owner copies the link and sends it themselves, so send it
  over a channel you trust. If the install has mail settings, the owner can
  also email it; the email holds only the link, the owner's name and the
  install's address, and the mail password stays in `.env` and is never
  logged.
- Opening an invite or reset link counts against the same per-address limit
  as sign-in, and every kind of dead link gets the same answer.
- Removing someone from the workspace ends all of their sessions. Changing
  your password needs the current one and ends your other sessions; using a
  reset link ends all of them.
- An owner who is locked out can get a reset link from the server with
  `python manage.py reset_link <email>`. The reasoning is in
  [`docs/decisions/0020`](docs/decisions/0020-people-and-accounts.md).

- `.env.example` binds the web port to `127.0.0.1`, keeping a fresh
  install off the network until you put a Cloudflare Tunnel or reverse proxy in
  front (or explicitly set `OPENOPTIMIZE_BIND` in `.env`).
- Every response carries a content security policy: scripts load from the
  install only and nothing may frame the app.
- The page fetcher refuses private and local addresses, checks every
  redirect, and connects to the address it checked, so a name that changes
  its answer cannot point it inside your network.
- Link tokens are written as `[redacted]` in the access log and the app's
  own log. A reverse proxy in front keeps its own log: treat that log as
  holding working links, or redact it there too.

## What was reviewed before 1.0

One pass in December 2026 ([issue #64](https://github.com/OpenOptimize/openoptimize/issues/64),
[decision 0024](docs/decisions/0024-security-review-choices.md)). What was
checked, and how:

- **Every route** is walked by `backend/tests/test_security.py`: each needs
  a session unless it is on a short list of open routes, each one that
  changes something needs the CSRF token, and none reaches a brief, link,
  person or invite in another workspace.
- **Sessions:** the cookie is `HttpOnly` and `SameSite=Lax`, and `Secure`
  when `OPENOPTIMIZE_SECURE_COOKIES` is on. A session lasts 30 days.
- **Share links:** a link reaches its one brief and its draft, nothing else
  in the workspace. A view-only link cannot save or upload. A revoked link
  stops at once.
- **Page fetching:** private, loopback, link-local and IPv4-in-IPv6
  addresses, a redirect to a private address, and a name that changes its
  answer between the check and the request.
- **Draft content:** a stored draft is data and is drawn by the editor's own
  rules, which drop scripts, event handlers and links that would run as code.
  Exports do the same.
- **Uploads:** type by content, size limits, serving headers.
- **Logs and errors:** API keys are sent as headers and are not logged. Error
  pages give no detail with `DJANGO_DEBUG` off.
- **Dependencies:** the packages that ship were checked against GitHub's
  advisory database through the repository's alerts, and their licences read.
- **Backup and restore:** the steps in the README were tried on a copy.

Known and accepted, so you can plan around them:

- A share link does not expire. Revoke it when the work is done.
- Whoever reaches a fresh install first becomes its owner. Finish setup
  before the address is public.
- HTTPS is the reverse proxy's job, as is the `Strict-Transport-Security`
  header.
- Images uploaded before metadata stripping was introduced may still carry
  camera metadata. Images linked from another site are stored and served by
  that site.
- OpenOptimize has had no outside audit.

## Supported versions

Only the latest release receives security fixes.
