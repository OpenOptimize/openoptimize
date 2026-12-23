# 0067: AI facts say what they are about, and never contradict each other

**Status:** accepted (2026-12-22). Issue #322. Amends [0043](0043-ai-answer-facts.md): how an answer is read into
claims, and which claims can be facts. What is asked of the engines, what it costs and how two claims are matched
stay as they were.

## Context

A fact is a line a writer ticks when the draft covers it (decision 0049), and that #206 would check against the
draft. Ten real keywords showed facts nobody could tick or check: page titles, amounts with no subject ("Touch Dry:
6–8 hours."), bare list entries ("Weight of the chicken."), sentences leaning on the one before ("This allows the
juices to redistribute") and pairs that contradict each other ("Touch Dry: 1–2 hours." beside "Touch Dry: 6–8
hours.").

The answers were not at fault. Each engine had said which paint it meant, in the heading above the line, and the
builder threw headings away. The same eight answers gave both drying times.

## Decision

- **Links and pictures on a line of their own are not claims.** They are pages the answer points to, and their text
  is a title. So is any line that matches the title of a page the answers cite, or holds " | ".
- **A line that needs its heading is given it.** A list item gets the heading or parent item above it when it is an
  amount or a name with no verb, and either has no label or has a label the same answer uses under another heading.
  "Oil-Based Paints" over "Touch Dry: 6-8 hours" reads "Oil-Based Paints, touch dry: 6-8 hours." A label used once is
  left as written. When the nearest heading repeats too ("Drying times" under each paint), the one above it is added.
- **A claim given its heading only matches a claim about the same thing.** At least two thirds of the heading's
  words must be in the other claim, or one heading's words must all be in the other's. The same hours for two paints
  are two facts.
- **A line's label carries past a semicolon** to a part that starts with an amount: "Equifax: 661–734 is good;
  735–852 is very good" gives Equifax both bands.
- **Only a line that reads on its own can be a fact.** It must say or ask for something, or give a labelled amount,
  and must not open by pointing back ("this", "they", "keep them"). A line that fails still counts as an answer
  backing a fact that says the same thing in full.
- **Contradicting facts are settled, not shown side by side.** Two facts contradict when one says nothing the other
  does not, less the amounts, and either exactly one kind of amount differs with no overlap, or one says to and the
  other says not to. Different currencies are different kinds of amount. "2 or 4 weeks" does not allow 3, and "less
  than 40%" disagrees with "at least 40%". A plain "40%" is close enough to agree with either.
  - **Different answers disagree:** the fact more answers back stays. On a tie neither stays: the answers agree on
    nothing there.
  - **The same answer gives both amounts:** they are for two cases it did not name in the line, and no heading
    settled it. Neither stays, because a writer could not know which to cover, unless the answers that give only one
    of them outnumber all that give the other.
  - **The same answer gives both pieces of advice:** both stay. It is a rule and its exception, or an order of steps.
- **Still deterministic.** Verbs and pronouns come from the small English spaCy model the builder already reads terms
  with. It is pinned, runs on this machine and gives the same tags for the same text. No language model is asked.
- Builder version `0.10.0`.

## Consequences

- Fewer facts, and each can be read alone. The brief keeps the answers in full, so what was dropped can still be read.
- A tick is held by the fact's text (0049). A fact that gains its heading is a new text, so a rebuild drops that tick.
  Briefs are not changed until they are rebuilt.
- When engines disagree, the brief shows the majority's claim and does not say there was a disagreement.
- Known limits:
  - The model can misread an instruction's first word as a name. A short list of common instructions and a second
    reading ("you should ...") catch most; one that slips through is dropped.
  - A useful line that opens with "it" is dropped even where the topic makes it plain ("Store it in a dry place").
  - An amount with a label used once and no verb is kept as written, even when its heading would help ("Water-based
    paint: about 2–4 weeks").
  - "It" is taken to mean a thing named earlier in its own sentence, right or wrong ("Check the forecast before
    applying it").
  - A table is still not read, though it often holds the clearest amounts. (Read since [0073](0073-close-amounts-and-tables.md).)
  - Two facts that disagree in different words are not seen as a pair.

## Considered

- **Showing both sides of a disagreement.** Rejected: a draft cannot cover both, so a full list could never be ticked.
- **Joining a leaning sentence to the one before it.** Rejected: it makes facts of two claims, which are the hardest
  to tick or check.
- **Asking an engine to rewrite the facts.** Still ruled out by the 500-character prompt limit and the variation it
  would add (0043).
