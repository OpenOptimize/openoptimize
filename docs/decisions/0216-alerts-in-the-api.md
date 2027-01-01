# 0216: The API and MCP server read alerts, and say what a list leaves out

**Status:** accepted (2026-12-31). Builds on [0210](0210-alerts-engine.md) and [0094](0094-search-console-figures-are-queried-freely.md).

## Decision

- **Reading only.** Resolving, dismissing, setting up checks and choosing where alerts go stay in the app. An agent that puts an alert away could hide it from the person who needs it.
- **Only for a token made by an owner or an admin,** as in the app, asked on every request.
- **A list says why it may be short.** `notes` names the checks that are off, those that can't answer yet and why, those that haven't looked yet, and a site nothing has looked at. An agent would otherwise take an empty list to mean that all is well.
- **Statuses are the app's.** A snooze that has ended counts as open, in the app, the API and the weekly summary alike. They read through one module, `alerts/reading.py`.
- **A figure that isn't known is `null`,** never 0.

## Consequences

- The names of checks are part of the API now, so they don't change.
- Where alerts go isn't in the API, so nothing there can show a Slack address.
