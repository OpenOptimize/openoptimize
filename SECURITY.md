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
  person's own address. The reasoning is in
  [`docs/decisions/0014`](docs/decisions/0014-sign-in-attempt-limit.md).
- Shared writer links carry a 192-bit random token and can be revoked.
- An uploaded image is accepted only if its own bytes are a PNG, JPEG, GIF or
  WebP, whatever it is named. It is served as that type with `nosniff` and a
  sandboxing `Content-Security-Policy`, so it cannot run as a page. Anyone
  with an image's address can see it: the address holds a random id and is
  the proof of access, like a share link. See
  [decision 0023](docs/decisions/0023-images-in-a-draft.md).
- Two roles. Owners invite people, change roles, remove people and make
  password reset links; members cannot. A workspace always keeps at least one
  owner.
- Invite and reset links carry a 256-bit random token, work once, and expire
  (invites after 7 days, reset links after 24 hours). Only a hash of the token
  is stored. OpenOptimize sends no email: the owner copies the link and sends
  it themselves, so send it over a channel you trust.
- Opening an invite or reset link counts against the same per-address limit
  as sign-in, and every kind of dead link gets the same answer.
- Removing someone from the workspace ends all of their sessions. Changing
  your password needs the current one and ends your other sessions; using a
  reset link ends all of them.
- An owner who is locked out can get a reset link from the server with
  `python manage.py reset_link <email>`. The reasoning is in
  [`docs/decisions/0020`](docs/decisions/0020-people-and-accounts.md).

## Supported versions

OpenOptimize is pre-1.0. Only the latest release receives security fixes.
