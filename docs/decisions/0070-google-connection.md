# 0070: Connecting Google for an organisation or a workspace

**Status:** accepted (2026-12-23). Uses the sealing of [0042](0042-share-link-tokens-sealed-at-rest.md) and [0044](0044-webhook-secrets-sealed-at-rest.md), the roles of [0051](0051-access-per-workspace.md) and the lock order of [0040](0040-export-and-delete-a-workspace.md).

## Context

Search Console is the next source of data for sites. Reading it needs a Google
account's permission, which Google gives as a refresh token: a credential that
works until it is taken back. An agency may have one Google account that sees
every client, or a client who will only share their own.

## Decision

- **The install brings its own Google client.** `OPENOPTIMIZE_GOOGLE_CLIENT_ID`
  and `OPENOPTIMIZE_GOOGLE_CLIENT_SECRET`, both or neither. Without them
  nothing offers to connect. They are named for Google, not for Search Console,
  so signing in with Google (#193) can use the same client.
- **Two levels.** An organisation has at most one connection, which every
  workspace in it can use, and each workspace at most one of its own. They are
  two tables, so each row names its owner and a workspace's own connection is
  never reached from a sibling. Owners and admins manage both: those are
  organisation roles already.
- **Read-only Search Console and nothing else** is asked for
  (`webmasters.readonly`). Not even an email address, so the screen says who
  connected and when, not which Google account it was. A grant without that
  scope is refused, since Google lets people untick it.
- **The code flow with PKCE.** `state`, the PKCE verifier, the level, the
  workspace and the person are kept in the session, and used once within 15
  minutes. The answer counts only in the browser that started it, for the same
  person, still in the same workspace and still allowed. The role is read
  again under lock when the token is saved.
- **Google only returns to this install.** The redirect address is the trusted
  origin for the host in use, else the first configured one, else the request's
  own host, which `DJANGO_ALLOWED_HOSTS` has checked. After Google the browser
  always goes to Settings → Sites with one of a fixed set of words. The
  callback's query is taken out of the access log, as it holds the code.
- **The refresh token is sealed at rest** with the link key under its own
  label, with the row's id inside, as webhook secrets are. It is unsealed in one
  function, `connections._token`. No response, log, export or error carries it.
  Access tokens last an hour and are never stored.
- **A connection that stopped says so.** When Google answers `invalid_grant`,
  or the sealed token can't be read, the row is marked and the screen shows
  Reconnect. Refused install keys are named as that. Google not answering
  changes nothing. The screen asks Google each time it is opened by someone who
  manages the workspace, as the app has no scheduler ([0005](0005-background-jobs-in-postgres.md)).
- **Disconnecting deletes first, then revokes.** The row goes in a
  transaction, then Google is told outside it. If Google can't be told, the
  screen says to remove the access in the Google account.
- **Reconnecting never revokes the old token.** Google's revocation ends every
  token the account has given the project, so it would end the new one too. For
  the same reason, disconnecting stops any other connection made with the same
  Google account. The dialog says this, and the other level is checked after.
- **Deleting a workspace deletes its token but does not revoke it.** The
  deletion is one transaction with no network calls, and a revoke could end a
  sibling's connection. The organisation's connection goes with its last
  workspace. The export leaves both out.

## Consequences

- Whoever runs an install has to make a Google client once. The guide has the
  steps. A client left in Google's testing mode loses each connection after 7
  days.
- Changing the link key means connecting again.
- If one Google account is connected in two places, disconnecting either ends
  both. Only Google could change that.
