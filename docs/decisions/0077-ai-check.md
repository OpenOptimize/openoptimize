# 0077: The check behind the AI search score

**Status:** accepted (2026-12-26). Builds [0074](0074-ai-search-score.md). Amends [0043](0043-ai-answer-facts.md) and
[0047](0047-providers-and-shared-cache.md), under which no model read a draft, and [0049](0049-fact-checklist.md).

## Context

Decision 0074 says what the score is: a small model labels which facts a draft covers, when the writer asks, and the
scorer turns the labels into a number. It leaves open where the labels live, who may pay for a check, what happens when
one fails, and what is kept of the draft that was sent.

## Decision

**What is kept**

- The draft holds the last check (`Draft.ai_check`): each fact's label and the sentences it rests on, by the fact's text,
  with the model, the draft's revision and the time. A share link and a workspace export carry it. A duplicate does not.
- The writer's own say is two lists of fact texts. `facts_ticked`, from 0049, is "covered"; `facts_missing` is new. One
  request sets or clears the choice for every fact of a point, so similar facts never disagree. As in 0049 it does not
  raise the draft's revision, and an editing share link may do it.
- **The number is never stored.** It depends on the labels, the choices, the text and the workspace's split, so a kept
  number would fall behind one of them. The scorer works it out wherever it is shown. This differs from the content score
  (0038): a changed split applies to every draft at once, with no rebuild and no new check.
- The brief holds each ranking page's three parts (`Brief.ai_pages`) and what they were made from. A rebuild that changes
  the facts or pages makes them stale, and the next check works them out again.

**The check is a background job**, `check_draft`

- Owners, admins and members can start one, the same people who can build and import. Guests and people with a share
  link see the result and can change ticks, but cannot spend. It goes through the workspace's budget like a build, with an
  estimate that grows with the number of facts.
- It is refused, before anything is paid for, when it could say nothing: an empty draft, a language other than English,
  too few facts, a brief that is not ready, or a draft changed since the writer's page loaded. A second press for the
  same draft and facts joins the check already going; after a save or a rebuild it starts another.
- **A failed request is never read as "missing".** If the model could not be asked about any one fact, the whole check
  fails and the last labels stay. A fact the model was asked about three times and never labelled is missing.
- A check sends only the text it was asked about. If the draft is saved again before a queued check starts, that check
  stops and says so. It pays for no more ranking pages than the budget was asked about.
- Access is checked again before each handful of requests. Labels never replace those of a newer revision,
  and a check stops, saving nothing, when the brief was rebuilt with other facts or pages meanwhile.
- The draft's labels are saved before the ranking pages are read, and trouble with a page never fails the check.
  If the worker stops in between, the next attempt goes straight to the pages. When failed checks left too few pages for an
  average, the next check tries again. When pages could not be read, a check a day later does. A brief with fewer than three
  usable ranking pages can have no average, so none are paid for.
- Checks have worker threads of their own (`WORKER_CHECK_THREADS`, 2), so a slow one never holds up an import or a build.
- **A lost reply may be paid for twice.** If DataForSEO charged for a request whose reply never came, pressing the button
  again asks again. A build waits a day in that case; here someone is waiting, and a request costs about a tenth of a cent.
- **Ranking pages are never paid for again.** They are read as the build read them, from the cache or directly. One that
  would need a paid read is skipped.

**What leaves the install.** The sentences of the draft closest to each fact go to Google's Gemini through the install's
DataForSEO account, only when someone presses the button. The reply is cached for 30 days so the same text is not paid
for twice. An empty reply is not kept, as it would stand as "missing" for a month: a fact the model never answers for costs
up to two more requests at each press. The cache holds a hash of what was sent, never the text. The reply is cut
down to letters and line numbers before it is kept.

**The public API and MCP read the score** (`GET /api/v1/briefs/{id}/ai-score`, `get_ai_score`). They cannot start a check
or change a tick. Letting an assistant tick facts over MCP would cost nothing and is left open.

**Facts leave out offers to the reader** from builder 0.16.0: "If you tell me about the house, I can…" and prompts such
as "…to help me fall asleep". Words in quotation marks are left alone: "End the email with 'Let me know…'" is a fact.

## Consequences

- A check costs about 0.7 US cents, and the first on a brief about 3 US cents more.
- The check needs a DataForSEO login. Without one the fixed rules still run, but there is no number.
- An edit leaves the labels as they were, so the app has to say they are from an earlier version.
- Only one model is supported. Another needs its own test first.
