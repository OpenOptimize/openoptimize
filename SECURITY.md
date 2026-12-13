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
  [`docs/decisions/0013`](docs/decisions/0013-sign-in-attempt-limit.md).
- Shared writer links carry a 192-bit random token and can be revoked.

## Supported versions

OpenOptimize is pre-1.0. Only the latest release receives security fixes.
