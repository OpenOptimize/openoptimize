# 0020: People, roles and links instead of email

**Status:** accepted (2026-12-15); email made optional (2026-12-17, #151);
roles amended by [0051](0051-access-per-workspace.md) (2026-12-20)

> Amended by 0051: there are now five roles, set per workspace. "Owner" below
> reads as owner or admin for managing people, except changing, removing or
> resetting an owner. Removing someone suspends their membership for 90 days
> instead of deleting it, anyone can leave, and an invite can go to an email
> that already has a login, who signs in to accept. Reset links work only for
> a login in no other organisation.

## Context

An install had one account, made at first run. Nobody could add a colleague,
change a password or get back into a forgotten one without the database. For
1.0 the maintainer asked for a thin version: invite by link, two roles, remove
a member, change your password, and a reset link an owner makes. No email
sending, no audit log, no per-brief permissions.

## Decision

- **Two roles, on the existing `Membership.role`.** An owner invites people,
  changes roles, removes people and makes reset links. A member does
  everything else, including every brief and shared link in the workspace.
  Everyone can see who is in the workspace; only owners see pending invites.
  There is no per-brief access.
- **There is always an owner.** The last owner cannot be made a member or be
  removed. The check runs with every membership in the organisation locked,
  so two owners demoting each other at once cannot both succeed. An owner
  cannot remove themselves; another owner does it.
- **Email is optional.** An invite or reset produces a link that the owner
  copies and sends however they like. Email needs a provider, credentials,
  deliverability and bounce handling, which is a lot of setup for a
  self-hosted tool used by a small team that already talks to each other, so
  an install without mail settings sends nothing and works exactly as before.
- **When mail is set up, it is a second way to send the same link.** The
  SMTP settings (`OPENOPTIMIZE_MAIL_*`) live only in `.env`, and go through
  Django's own SMTP backend, so there is no new dependency. "Send by email"
  appears beside the link only for owners and only when a host and a from
  address are set. The link is still shown to copy.
- **An email holds the link, the sending owner's name and the install's
  address**, in one sentence, and nothing else: not how long the link works
  (a link emailed hours after it was made would say the wrong thing), and
  nothing about the workspace or its briefs. The owner's name is put on one
  line, so a name with line breaks cannot add lines to the email. It goes only to the invited email or the account
  being reset. The install's address is the first `DJANGO_CSRF_TRUSTED_ORIGINS`
  entry (the https address behind a proxy), else the request's own host, which
  `DJANGO_ALLOWED_HOSTS` already checks. The server command uses the same rule.
- **Sending needs the token, which only the owner's browser has**, because
  only the hash is stored. The browser sends it back and the server checks it
  against the live invite or reset link before mailing it, so a replaced, used
  or cancelled link cannot be sent.
- **A send is tried once.** A failure is shown to the owner in plain words and
  never retried behind their back; they can copy the link or choose to send
  again. The log records only that a send failed and the error's type: never
  the link, the server's reply or the mail password.
- **Links are single use and expire.** An invite works for 7 days, a reset
  link for 24 hours (constants in `config/settings.py`). A token is 32 random
  bytes; only its SHA-256 hash is stored, so a copy of the database does not
  hold working links. The link is shown once. Inviting the same email again,
  or making a new reset link, ends the older one.
- **Opening a link before signing in is limited like sign-in.** Each try
  counts against the per-address limit from 0014, and a link that never
  existed, has expired, was revoked or was already used all get the same
  answer. (0014 left share links unlimited because their tokens cannot be
  guessed; these tokens cannot either, but these links create accounts and set
  passwords, so the extra write on a miss is worth it.)
- **An invite never takes over an account.** If the invited email already has
  an active account, accepting is refused and the existing password is left
  alone. The person holding the link learns that the email has an account;
  the owner who made the invite learns nothing.
- **Removing someone ends their sessions.** Their membership is deleted. If
  they belong to no other organisation their account is deactivated and its
  password made unusable; Django drops a session whose account is inactive, so
  every browser they were signed in on is out at once. The row stays so their
  briefs keep an author. Inviting the same email again brings the account
  back with a new password.
- **Changing a password needs the current one** and is limited like sign-in.
  Django ties sessions to the password hash, so every other session ends; the
  one that made the change is moved to the new hash. Using a reset link ends
  every session and signs in the browser that used it.
- **An owner locked out with no other owner** runs
  `python manage.py reset_link <email>` on the server, which prints a reset
  link. Whoever can run that already holds the database, so it answers plainly
  when the email has no account.
- **Passwords** go through Django's validators, as at first run.

## Consequences

- Adding someone takes one copy and paste, or one click where mail is set up.
  An install with no way to send mail works as it did before.
- An emailed link is as safe as the mailbox it lands in, the same as a link
  sent any other way.
- A link sent over an insecure channel is as good as a password until it is
  used or expires. The short reset window and single use keep that small.
- There is no record of who invited or removed whom beyond `created_by` on
  invites and reset links.
- One person still works in one workspace. `workspace_for` picks their first
  membership, so the refusal above also stops someone ending up in a second
  workspace they could never open.
