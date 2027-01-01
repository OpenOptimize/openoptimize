# 0070: Connecting Google for an organization or a workspace

**Status:** accepted (2026-12-23). How many accounts there can be, what Google is asked for and what a disconnect tells it were changed by [0140](0140-several-google-accounts.md). Uses the sealing of [0042](0042-share-link-tokens-sealed-at-rest.md) and [0044](0044-webhook-secrets-sealed-at-rest.md), the roles of [0051](0051-access-per-workspace.md) and the lock order of [0040](0040-export-and-delete-a-workspace.md).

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
- **Two levels.** An organization has at most one connection, which every
  workspace in it can use, and each workspace at most one of its own. They are
  two tables, so each row names its owner and a workspace's own connection is
  never reached from a sibling. Owners and admins manage both: those are
  organization roles already.
- **Read-only Search Console and nothing else** is asked for
  (`webmasters.readonly`). Not even an email address, so the screen says who
  connected and when, not which Google account it was. A grant without that
  scope is refused, since Google lets people untick it.
- **The code flow with PKCE.** Each start is a row (`ConnectAttempt`) with the
  PKCE verifier, the level, the workspace, the person, and hashes of `state` and
  of the session. An answer takes the row by deleting it, so it is used once,
  within 15 minutes. It is not kept in the session: coming back from Google would
  then save an old copy of the session over a sign-out or a change of workspace
  made meanwhile. The answer counts only in the browser that started it, for the
  same person, still in the same workspace and still allowed. It never replaces a
  connection someone else made since it was started. The role and the stored
  session are read again when the token is saved, with the role locked.
- **Google only returns to this install**, at the address the browser is on: the
  request's `Origin`, which the CSRF check has already matched to the install.
  Any other of its addresses would not have the session. After Google the browser
  always goes to Settings → Sites with one of a fixed set of words. The
  callback's query holds the code, so it is taken out of the app's own logs. A
  proxy in front keeps its own, and the guide says so.
- **The refresh token is sealed at rest** with the link key under its own
  label, with the row's id inside, as webhook secrets are. It is unsealed in one
  function, `connections._token`. No response, log, export or error carries it.
  Access tokens last an hour and are never stored.
- **A connection that stopped says so.** When Google answers `invalid_grant`,
  or the sealed token can't be read, the row is marked and the screen shows
  Reconnect. Refused install keys are named as that. Google not answering
  changes nothing. The screen asks Google each time it is opened by someone who
  manages the workspace, as the app has no scheduler ([0005](0005-background-jobs-in-postgres.md)).
- **Disconnecting deletes, then revokes.** The row goes in a transaction, then
  Google is told outside it. If Google can't be told, the screen says to remove
  the access in the Google account. Until Google has answered, a row in `Ending`
  stops anything new being connected anywhere on the install, as the revocation
  could end the new grant too. When Google didn't answer it may still act
  late, so the row then counts for two minutes, as one left by a crash does. A
  grant given before an ending finished may have ended with it, so it isn't kept. A disconnect names the connection the person saw, so it never ends
  one made since.
- **Reconnecting never revokes the old token.** Google's revocation ends every
  token the account has given the project, so it would end the new one too. For
  the same reason, disconnecting stops any other connection made with the same
  Google account. The dialog says this, and the other level is checked after.
- **Deleting a workspace deletes its token but does not revoke it.** The
  deletion is one transaction with no network calls, and a revoke could end a
  sibling's connection. The organization's connection goes with its last
  workspace. The export leaves both out.

## Consequences

- Whoever runs an install has to make a Google client once. The guide has the
  steps. A client left in Google's testing mode loses each connection after 7
  days.
- Changing the link key means connecting again.
- If one Google account is connected in two places, disconnecting either ends
  both, in another organization on the install too. Only Google could change
  that. The one that stopped shows Reconnect.
