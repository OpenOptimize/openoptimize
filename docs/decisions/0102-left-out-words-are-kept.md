# 0102: A brief keeps the words it left out, and why

**Status:** accepted (2026-12-29). Issue #451.

## Context

A brief shows the terms it chose and nothing about the words it did not. Someone who expected a word
could not tell whether the pages never use it, whether a rule dropped it or whether it just missed the
limit, and could only type it in and see. Only Google's words had a reason
([0078](0078-google-language-data.md)).

## Decision

- **The builder saves them, in `dropped`**: `term`, `pages` (how many of the pages read use it) and
  `out` (one reason). They cannot be worked out later, as the pages' text is not in the brief.
- **It is a record, not a rule.** Reasons are noted as terms are chosen and the list is made after. No
  term, weight or range changes. A test holds nine briefs to what they were before.
- **On at least three pages, by the scorer's count**, with the spellings the word would have as a term.
  The builder's own count of a word is lower when some pages use it as a verb, and a figure that
  changed once the word was added would look wrong.
- **One reason, the first.** Rules run in order, and the first is the one that decided. A phrase of
  Google's refused for its shape says so here, though Google's own list calls it `repeat`.
- **A word in the brief under any spelling is not listed**, nor is one the person added or left out.
  The scorer decides what is the same word.
- **No limit on how many.** The list is ordered instead: words that only missed the limit, then the
  rest, then everyday words and words that are not nouns, each by TF-IDF.
- **Words that are never a candidate alone are listed, phrases are not.** "Deionised" is worth
  explaining. Every run of neighbouring words on three pages is not.
- **Ticked words are added in one rebuild**, through the same request as typing one in.
- **A change of terms never searches again.** The rebuild reads the pages the brief already reads. A
  search that is not saved, as for the sample brief, is taken from the brief itself, and so are its AI
  answers when that is the main keyword's. This covers a term typed in too
  ([0013](0013-term-controls.md)). **Rebuild brief** is unchanged: it buys what is no longer saved.
- **Everyone who can see the brief can see the list**, share links and the API's `data` included. It
  holds nothing the pages do not say. Only people who can change the brief get ticks.
- **The scorer is not sent it**, like the AI answers and Google's words.

Builder version `0.21.0`. The scorer is unchanged. A brief built before says to rebuild.

## Consequences

- A brief is larger. On the test briefs 35 to 100 words were kept, adding 2 to 5 KB to briefs of 3 to
  12 KB. On five sets of long pages it was 99 to 429 words, adding 5 to 21 KB to briefs of 12 to
  31 KB. Four in five or more of the words on long pages are everyday ones.
- A new rule that drops a word has to give its reason, or the word is listed as `few`.
- A change that means to choose different terms has to save the test's briefs again.
