# 0076: Backend tests run in four parts in CI

**Status:** accepted (2026-12-26). Changes where CI runs the tests of
[0062](0062-browser-tests-against-the-backend.md).

## Context

The "Backend and brief builder" check took 22 to 28 minutes, nearly all of it one
pytest process (issue #385). The time is spread across 3,461 tests. The 20 that
take over 5 seconds, most of which undo and redo migrations, are about a tenth of
it. About half is setting up and cleaning up around each test, mostly emptying the
tables after tests that use real transactions. Creating the database takes about
10 seconds, and a Postgres that never waits for the disk was no faster over the
first 90 seconds.

## Decision

- **Four CI jobs share the suite, each with its own Postgres.** Each runs
  `uv run pytest --part=N/4`. The option lives in `backend/tests/parts.py`.
- **Tests are dealt out one at a time, in order of name.** Tests of one kind sit
  together and take about as long as each other, so the parts come out even with
  no file of timings to keep. Every test is in exactly one part, and a new test
  needs nothing done.
- **"Backend and brief builder" is now a last job that reads the results.**
  Branch protection requires that name. It always runs, and passes only when every
  part and the backend lint, migration and browser checks succeeded. A failed,
  cancelled or skipped part fails it.
- **Docker Hub is the fallback for the Postgres image.** Amazon's registry
  (decision [0035](0035-official-images-from-amazon-mirror.md)) had already refused
  this check nine times with "Data limit exceeded", and more jobs mean more
  downloads. The backend jobs still ask Amazon first.
- **No pytest-xdist.** It would run the parts as worker processes on one machine.
  Our time limits end a stuck process from inside (`backend/tests/timelimit.py`),
  and separate jobs keep that, and the lock-order check, exactly as they were.

## Consequences

- To use more or fewer parts, change the `part` list in `ci.yml`. Nothing else
  names the number.
- A test must not rely on another having run before it: the two may be in
  different parts.
- CI uses about the same machine time in total, plus under a minute of set-up for
  each extra job.
- `npm run check` still runs the suite in one go.
