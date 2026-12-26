# 0078: Google's language data can add terms

**Status:** accepted (2026-12-26). Issue #380.

## Context

Until now a brief's terms came only from our own reading of the ranking pages, and `AGENTS.md` keeps outside models
out of term selection. Our rules miss some words that matter. "Yeast" never made the list for a sourdough keyword,
because it is nearly always "wild yeast", which our rules treat as the term. "PC" is too short for them.

Google's Natural Language service names the things a text is about and says how central each one is to it. It is an
outside model, so the same text could get a different answer next year.

## Decision

- **An outside model is allowed here because its answer is saved.** Each reply is cached by the exact text sent, and
  what the brief needs from it is kept in the brief. A saved brief never changes because Google's answer did, and
  rebuilding from the cache gives the same terms and makes no new call. The score is still worked out by the scorer
  alone, with no call to anything.
- **It is optional and off without a key.** `GOOGLE_LANGUAGE_API_KEY` is set in the environment, for the whole
  install. Without it nothing is asked, replies already saved are not used, and the brief is the same as before apart
  from its version. It is a fifth role, `language`, beside those in [0047](0047-providers-and-shared-cache.md).
- **Only the ranking pages' main text is sent**, up to 100,000 characters a page, never the draft. English briefs only,
  as our lists of everyday words and places are English.
- **Version 1 of the service**, because version 2 does not say how central a word is.
- **A word becomes a term when Google finds it on at least 3 pages**, it is used 22 times per million or less in general
  English, as written and in its base form (for a phrase, its rarest word), and it passes the place, competitor-name and repeat filters. Numbers, prices,
  dates, phone numbers and addresses are ignored.
- **One repeat filter is looser for these words.** A single word normally needs 30% of its uses outside longer phrases.
  Google has read the word as a thing of its own, so it only has to turn up outside its longer terms on enough pages, as
  every term must. Without this "yeast" would still be lost.
- **Google only adds.** Its words come after the limit of 60 and never set the highest TF-IDF in the brief, so no other
  term is dropped or gets a new weight or range. Tiers are shares of the list, so a longer list can move a term near an
  edge into another tier, and more terms can raise the target for terms in subheadings by one.
- **A word matched as a term already in the brief is that term.** It is marked, and its weight, spellings and place stay.
- **Adding the sample brief never asks Google**, even with a key. Rebuilding it later does, like any brief.
- **An added word is a term like any other**, with spellings, a range, a weight and a tier.
- **All the pages or none.** If one page fails, the brief is built without Google and says why. A brief made from some of
  the pages would change when the rest arrived. Replies that did come stay cached, so trying again pays only for the
  others. A request that got no reply is not sent again in the same build and
  is recorded, as it may have been charged. A reply that was paid for but cannot be used is not asked for again for a day.
- **The key goes in a header, never in an address**, since addresses are logged. Errors are our own fixed words: nothing
  Google or the HTTP library said is repeated.
- **No price is recorded.** Google does not say what a call cost, so a call is recorded as units of 1,000 characters at
  US$0. The Usage screen shows the units and says they are not in the totals or the budget.

What a brief keeps, in `google`: either `error`, or `entities`, each with `id`, `name`, `type`, `salience` (averaged over
every page read), `pages` (`page` counts from 0 in the order the pages were read, with `salience` and `mentions`),
`wikipedia` and `mid` when Google gives them, and either `term` (the term's id) or `out` (why it is not one: `pages`,
`common`, `place`, `brand` or `repeat`). A term Google recognises has `google`, its entity's id, whether or not our own
rules had found it. Words found on one page are only counted, in `unlisted`: they are most of what Google returns.

Builder version `0.17.0`. The scorer is unchanged.

## Consequences

- With a key, a rebuild moves scores. On 62 saved ranking pages for 7 keywords the typical move was 1.5 points and
  the largest 6; 50 pages moved by 3 or less. Counting the change to TF-IDF in [0075](0075-tf-idf-weights.md) as well, the
  typical move was 2 and the largest 9. Settings and the rebuild screens say that adding a key can change a score.
- 4 to 22 words were added per keyword. Most are useful ("yeast", "blockage", "insecticide"). Some are weak
  ("patch", "premium", "consistency"): they pass every rule. Anyone can leave a term out.
- The competitor-name filter still costs some good words, such as "plumber" when a competitor's address contains it.
- A brief is up to about three and a half times larger with Google's words in it.
- Two installs with and without a key build different briefs for the same keyword.
