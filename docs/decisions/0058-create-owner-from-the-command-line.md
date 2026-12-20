# 0058: Create the first owner from the command line

**Status:** accepted (2026-12-21)

## Context

The first owner could only be made in the browser, on the setup page. On an
install open to the internet, whoever loads that page first after an install
or a reset becomes the owner. A public demo has no safe way to avoid the race.

## Decision

- **`manage.py create_owner --email <email>`** makes the first owner, their
  organisation and workspace. It calls `create_first_owner`, the function the
  browser setup uses, so both paths take the same lock, make the same rows and
  agree on who is first.
- **The password never travels as an argument.** It is asked for twice at a
  prompt, or read from `--password-file`. It is not printed, and the command
  does not say anything about it beyond success or the password rules.
- **It refuses once an owner exists**, before asking for a password, and
  changes nothing. If the browser setup wins the race while the command waits
  for the password, the command still refuses.
- **`OPENOPTIMIZE_SETUP_IN_BROWSER=false` is added.** It turns the setup page
  off: the session no longer reports `setup_needed`, and `POST /api/setup`
  answers 403. We added it because the command alone does not close the window
  between an install starting and the command running; with the setting off,
  that window has no owner to take. It defaults to on, so a normal install
  behaves as before. The command works either way.

## Consequences

- A public install can be locked before it is opened to the internet.
- With the setting off and no owner yet, the sign-in page shows and nobody can
  sign in until `create_owner` runs. The install guide says so.
- No migration and no change to the browser setup for installs that leave the
  setting alone.
