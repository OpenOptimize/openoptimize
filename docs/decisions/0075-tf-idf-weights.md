# 0075: Terms are weighed by TF-IDF against general English

**Status:** accepted (2026-12-26). Issue #379.

## Context

A term's weight was a mix of four signals: pages that use it (45%), how particular it is to the topic (25%), use in
headings (15%) and match to the keyword (15%). We chose those shares ourselves, so they were hard to explain or
defend. TF-IDF is a standard measure that people who work in search already know.

We compared ways of choosing terms on 7 saved keywords. Each picked terms from most of the ranking pages. We then
checked how many of those terms turned up on ranking pages it had not seen, and on pages about something else.

| Method | Unseen ranking pages | Unrelated pages | Gap |
| --- | --- | --- | --- |
| The four signals, with our filters | 59% | 5% | 54 |
| **TF-IDF against general English, with our filters** | 61% | 6% | 54 |
| TF-IDF against general English, no filters | 73% | 19% | 53 |
| TF-IDF among the ranking pages, smoothed, no filters | 67% | 21% | 46 |

The four signals did no better than TF-IDF. The filters are what keep a list on topic. Counting a use in a heading 2,
3, 5 or 10 times over picked no better terms, and neither did a boost for matching the keyword. This tests whether the
terms fit the topic, not whether pages that use them rank better.

## Decision

- **Weight = TF × IDF.** TF is the scorer's count of the term divided by the page's words, averaged over every page
  read. IDF is the log of how rare the term's words are in the general English list we already ship.
- **It is scaled as `0.5 + 2.5 × √(value ÷ highest in the brief)`.** Raw values bunch near the bottom. In a trial, the
  square root moved scores less than a straight share or a rank did.
- **A term someone typed in sets the highest value only if the pages share it anyway.** Otherwise adding a common word
  could pull down the weight of every other term.
- **Order, tiers, the limit of 60 and the padded-phrase filter use TF × IDF.** Every other filter, the tier shares,
  the long tail at 0.5 and the least weight of 2.0 for keywords and added terms stay.
- **Headings and keyword match no longer affect weight.** A term's detail still shows how many pages use it in a
  heading, and the check for terms in the draft's subheadings stays.
- **A brief keeps `signals` beside the new `tfidf`.** They are still true of the term, and copies of the Google Docs
  sidebar that people have already installed read them. The app shows the four bars only when a brief has no `tfidf`.
- Builder version `0.15.0`. The scorer is unchanged.

## Consequences

- A weight can be worked out by hand from the figures shown and explained in one line.
- A brief built before `0.15.0` keeps its weights and scores until it is rebuilt.
- Rebuilding moves scores. On 62 saved ranking pages for the 7 keywords, the typical move was 1 point and the largest
  6; 57 pages moved by 3 or less. More than a third of the main terms (109 of 284) changed tier.
- An early trial with simpler scoring had put the largest move at 4 points.
- An installed Google Docs sidebar shows the four old bars for a new brief until its copy is updated.
