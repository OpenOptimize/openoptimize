# 0038: Workspace setting for the score split

**Status:** accepted (2026-12-18). Extends [0009](0009-check-weights.md) and [0029](0029-seo-title-and-description.md).

## Context

The default score split is 65% coverage, 10% usage and 25% structure (decision 0029). Teams with different workflows want different weights — for example, a site whose CMS controls titles and headings may want structure at 0%, or an editorial team may want coverage only without docking points for repeating a term. Until now the **Scoring** screen let people experiment on a worked example, while saved briefs always used the default split.

Four things had to be settled: where the setting lives, which presets to offer, when a change takes effect, and how readers know a score does not use the defaults.

## Decision

- **Three integer fields on `Workspace`, defaulting to 65, 10 and 25.** `score_coverage`, `score_usage` and `score_structure` live directly on `accounts.Workspace` with a database check constraint requiring each to sit between 0 and 100 and the three to sum to 100. Every new and existing workspace gets the default split without missing-row edge cases, and every read or write scopes directly to the caller's workspace ID.
- **Owners change it; members can see it.** `GET /api/settings` returns the workspace's split, the default split and `can_manage` for any signed-in person in the workspace. `PUT /api/settings` requires the `owner` role (members receive HTTP 403), rejects non-integers, values outside 0–100 and totals other than 100 (HTTP 400), and updates only the caller's workspace.
- **Four presets, plus custom whole-number splits and a reset to defaults.**

  | Preset | Coverage | Usage | Structure | Use when |
  | --- | ---: | ---: | ---: | --- |
  | **Default** | 65 | 10 | 25 | Full scoring, including SEO title and meta description. |
  | **No structure** | 85 | 15 | 0 | Terms and target ranges only; structure checks carry no weight. |
  | **Coverage only** | 100 | 0 | 0 | Topic coverage alone; ignores range limits and structure checks. |
  | **No usage penalty** | 75 | 0 | 25 | Coverage and structure checks without docking points outside a term's range. |

  Custom splits accept any three whole numbers from 0 to 100 that add up to 100.

- **Stored on the brief at build time, never applied retroactively.** When a new brief is built or an existing brief is rebuilt (changing pages or adding/removing added terms), the worker passes `workspace.score_weights()` into `engine.build.build()`, which stores the fractions in `brief.data["weights"]` and scores the ranking pages against them. Existing briefs keep the split they were built with, so a writer's score never jumps mid-draft because an owner changed the setting. Leaving a term out does not rebuild and keeps the brief's split.
- **A score always matches its brief and its draft.** A rebuild publishes the new brief and rescores its draft in one transaction. Saves and rescores score the brief and draft as they are under their locks. While a rebuild runs, the brief keeps its data, and a save scores against that data, so a rebuild that fails leaves a score that matches the saved revision. If a save's score or a rescore fails, the score is cleared rather than kept. A failed save also sets its word count to 0, since the count comes from the same scorer; this replaces the fallback in [0004](0004-server-rescore-through-node.md). The briefs list says **Score unavailable** for a draft that has been saved, even one with only an SEO title and description. A draft nobody has saved (revision 0) is never scored, by a rebuild or a term change either, and says **Not started**. How the rows are locked so that this holds under concurrent requests and workers is set out in **Locks and job ownership** below.
- **No scorer changes.** `packages/scorer` already reads `brief.weights` and handles zero weights without division by zero, so one implementation of the score remains untouched.
- **Every API response that carries a brief or score returns `weights`.** The app API (`BriefRow`, `BriefOut`, `SavedOut`, `SharedOut`) and the public API (`/api/v1` `BriefSummary`, `BriefOut`, `ScoreOut`) return the brief's `weights`. List endpoints read `data__weights` in Postgres without loading the full `data` JSON blob.
- **Marked "Custom weights" wherever a score appears.** Any brief whose stored split differs from 65 / 10 / 25 shows a **Custom weights** label beside its score (in the briefs list, editor score panel, score explanation, ranking pages panel, shared writer view, Scoring screen, Google Docs sidebar including synced and newer-draft scores, and MCP text; the MCP `get_brief` and `wait_for_brief` results also return `weights`), with the exact split shown on hover and keyboard focus. Pre-0.6 briefs (70 / 20 / 10) are marked the same way because their split differs from the 65 / 10 / 25 default.
- **The Scoring screen starts at the workspace's split.** Opening **Scoring** loads the workspace's split as the starting point for the worked example, notes where those numbers come from, and links to **Settings**.

## Locks and job ownership

Every path that changes these rows follows one rule, so that concurrent requests, workers and recovery can neither deadlock nor leave a result from an older attempt:

1. **One order.** A transaction locks rows in this order and never goes back to an earlier step once it holds a later one: workspace (the build queue) → job → brief → share links (by id) → draft → upload quota → webhooks → webhook deliveries. It may skip any step. Writing a row it already holds is fine, which is how Django's cascade deletes rows a brief delete locked first. Saves, renames, term changes, retries, page choices (in the app and the public API), uploads, link creation, deletes, builds, page searches, imports, webhook claims, records, revocation and recovery all follow it. `backend/tests/test_lock_order.py` runs these paths and fails if any transaction locks out of order, or if a request reads the brief, its draft or its links again after its lock is released.
2. **One job per transaction.** Recovery puts back or fails each stale job in its own transaction, so one job's locks are never held while another job's settlement runs.
3. **Lock, then read.** A change locks the row it changes before reading what it depends on. The draft is read in a fresh query after the brief is locked, never joined into the locking query, because a joined row can come from before the wait. The answer is built inside the same transaction, before the lock is released, so a rebuild cannot publish between the change and what it reports. If the row has gone, the answer is 404, not a server error.
4. **An attempt owns its job.** A job attempt writes only inside `leased(job)`, which locks the job row and checks that the job is still running at that attempt. A stalled attempt whose job was put back or run again changes nothing.
5. **An outcome is written whole.** The transaction that writes a job's outcome also marks the job done or failed and records its settlement, including the webhook deliveries for the brief it left. A crash leaves all of it or none, so a job whose results are visible is never run again and no outcome loses its notification. A delivery attempt records its result and finishes its job together.
6. **Claims belong to attempts.** A webhook delivery is sent and recorded only while the job attempt that claimed it still runs. When the queue gives up on a delivery job, it releases claims left by that attempt or any earlier attempt of the same job, but never a later one's.

## Consequences

- Teams can tailor new briefs to their workflow without making scores opaque to writers or clients.
- Comparing two briefs built before and after a workspace split change is transparent because the **Custom weights** label and tooltip show the exact split each brief uses.
- Public API clients and AI agents receive `weights` on briefs and score responses without breaking existing fields.

## Considered

- **A per-brief weight override.** Left out of scope: inconsistent splits from brief to brief make scores harder for a team to read together.
- **Rescoring existing briefs when the workspace setting changes.** Rejected: a writer working on a draft should never see their score shift because someone changed a setting elsewhere.
- **A separate settings table.** Unnecessary while the workspace holds a single split; keeping the columns on `Workspace` guarantees every workspace has valid defaults from migration onwards.
