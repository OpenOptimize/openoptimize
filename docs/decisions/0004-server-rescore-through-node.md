# 0004: The server re-scores a saved draft by running the TypeScript scorer under Node

**Status:** accepted (2026-12-12)

## Context

The score has one implementation, `packages/scorer`, in TypeScript. The browser
runs it while someone types. The server must hold its own score for a stored
draft: the briefs list shows it, and a number that only ever came from a
browser cannot be trusted or reproduced.

The backend is Python. The options were to port the scorer to Python (two
implementations that must agree forever), to compile it to something Python can
load, or to run the same TypeScript from Python.

## Decision

On every draft save the API runs `node packages/scorer/src/cli.ts` as a child
process, sends it the brief and the stored document as JSON on standard input,
and stores the score, word count and scorer version it returns. The brief
builder counts terms on competitor pages through the same door
(`backend/engine/scorer.py`). Node 22.18 or later runs the TypeScript directly,
so there is no build step and no second copy of the code.

If the scorer cannot run, the draft is still saved. Its score is cleared and its
word count set to 0, and both are refreshed on the next save. (Until 0038 the old
score was kept, but it belonged to the previous revision and could carry other
weights; see [0038](0038-workspace-score-split.md).)

## Consequences

- One scorer. The browser, the server and the builder cannot drift apart.
- The backend image needs Node as well as Python.
- Each save pays for a Node start (tens of milliseconds). Saves are debounced
  in the editor, so this is fine at the first release's scale. If it ever is
  not, keep the same request and response shape and move to a long-lived
  scorer process; nothing else needs to change.
