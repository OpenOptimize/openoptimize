# 0014: Limiting repeated sign-in attempts

**Status:** accepted (2026-12-14)

## Context

Sign-in accepted any number of attempts, so nothing slowed down password
guessing. Postgres is the only datastore, so the count cannot live in Redis or
in a web worker's memory (there are several workers). The Docker setup
publishes the app's port directly, with no proxy of its own; people who serve
it over https put their own proxy in front.

## Decision

- **A table of recent attempts, and a few lines of our own code**
  (`accounts.SignInAttempt`, `accounts/throttle.py`). No new dependency.
- **Counted two ways, inside a 15 minute window.** Five failed attempts for
  one email, or twenty from one address, and the next attempt is refused until
  the oldest of them is 15 minutes old. The email limit stops guessing at one
  account from many addresses. The address limit stops one address working
  through many emails; it is looser because an office, or an install whose
  proxy is not declared, shares one address.
- **The attempt is written down before the password is checked**, under a
  Postgres advisory lock per key, so a burst of requests sent at once gets no
  more guesses than the limit. A sign-in that works deletes the rows for its
  email and its own row for the address. It leaves the address's other rows,
  so one working account cannot reset the count for guesses at another.
- **Refused attempts are not counted.** The wait runs down; trying again
  early does not restart it. While an email is locked the right password is
  refused too, otherwise the lock would mean nothing.
- **What the person sees.** `429` with "Too many sign-in attempts. Try again
  in N minutes." A wrong password is still `400` "That email and password do
  not match". Both are the same whether or not the email has an account:
  attempts are counted for any email typed, and Django already spends the
  same time hashing for an unknown email.
- **Emails are stored hashed** (SHA-256), because people sometimes type a
  password into the email box. Addresses are stored as they are; IPv6 is
  counted by /64, since one connection holds a whole /64.
- **The address is the one that connected**, unless
  `OPENOPTIMIZE_TRUSTED_PROXIES` says how many proxies of the install's own
  sit in front. Then it is the entry that many from the right of
  `X-Forwarded-For`, the one the outermost of those proxies added. The header
  is otherwise ignored, because whoever sends the request writes it.
- **Old rows are deleted** whenever an attempt is recorded. No scheduled job.
- **First-run setup has no limit.** There is no secret to guess: before setup
  anyone who can reach the page may create the account, and after it the
  route answers "already set up" without looking at a password.
- **Shared links have no limit.** A link's token is 24 random bytes (192
  bits). Guessing one is not feasible at any request rate, and a limit would
  add a write to every miss on a route that takes no sign-in.
  *Superseded by [0031](0031-shared-link-hardening.md):* guessing is still
  not the concern, but a holder of a valid link could use up the server, so
  shared routes now have per-link and per-address limits.
- The limits are constants in `config/settings.py`, not environment settings.
  Nobody has needed to change them yet.

## Consequences

- Guessing is held to five tries per 15 minutes per email, about 480 a day,
  which the password rules (ten characters, not a common password) make
  useless.
- Someone who knows a person's email can keep them locked out by failing on
  purpose. The lock lasts 15 minutes and the owner can end it sooner by
  deleting the rows. Counting per email and address together would avoid this
  but would let an attacker with many addresses guess freely, which is worse.
- Behind a proxy that is not declared, everyone shares the proxy's address and
  the address limit applies to the install as a whole. Twenty failures in 15
  minutes is roomy for a small team; the fix is the one setting.
- Setting `OPENOPTIMIZE_TRUSTED_PROXIES` higher than the real number of
  proxies lets a sender choose their own address and dodge the address limit.
  The email limit still holds.
