---
title: How the score works
description: What the score out of 100 measures, in plain words.
---

The score measures how well your draft covers what the pages ranking for your
keyword have in common. It is feedback for a writer: here is what readers of
those pages were told that your draft has not said yet.

It is **not** a prediction of rankings. Matching the ranking pages gets a
draft to parity with them. It does not say whether your page is accurate,
original or useful.

## Two promises

- **The same draft always gets the same score.** There are no language models,
  no randomness and no clock in the score. The browser and the server agree.
- **Every number can be explained.** Click the score or any term to see the
  working.

## The three parts

| Part | Share | What it asks |
| --- | --- | --- |
| **Coverage** | 65% | How many of the brief's terms does the draft use, weighted by how much each matters? The first uses count most, and you reach full credit at the bottom of the range. |
| **Usage** | 10% | How many terms sit inside their range? Below or above it earns half. |
| **Structure** | 25% | Does the page pass the checks: keyword in the title and the opening, terms in subheadings, and subheadings, paragraphs and images in range? And does the SEO title and meta description each have the keyword and a length in range? |

Of the 25 structure points, 15 are for the SEO title and meta description:
6 for the keyword in the SEO title and 3 each for its length, the keyword in
the description and the description's length. The other 10 are the checks on
the draft, half of them for the keyword in its title.

![The How the score adds up panel showing weighted bars for Coverage, Usage and Structure, individual passed and pending structure checks, and how the ranking pages score.](./images/score-breakdown.webp)

Briefs built before version 0.6 split the score 70, 20 and 10 and do not
score the SEO title or description. Each brief keeps the split and checks it
was built with, so its scores never change under it.

Word count is shown but carries no weight. Length targets only reward padding.

## Changing the score split

An owner or admin can change how the 100 points are split in **Settings**, in
**Scoring**. Members and viewers see the workspace's split on **How scores work**;
a guest sees a brief's split in its score's **Explain** panel.

You can pick a preset or enter any three whole numbers that add up to 100, and
reset back to the defaults (65, 10 and 25) at any time:

| Preset | Coverage | Usage | Structure |
| --- | ---: | ---: | ---: |
| **Default** | 65% | 10% | 25% |
| **No structure** | 85% | 15% | 0% |
| **Coverage only** | 100% | 0% | 0% |
| **No usage penalty** | 75% | 0% | 25% |

- **New and rebuilt briefs** store the workspace's split at build time.
- **Existing briefs** keep the split they were built with, so a writer's score
  never jumps mid-draft when the setting changes.
- **The split is the workspace's choice, so writers aren't reminded of it.**
  When a brief's split isn't 65, 10 and 25, the score's **Explain** panel gives
  it as one plain line, such as "This brief weights coverage 70, usage 10,
  structure 20." Nothing labels it. **Settings → Scoring** says when your
  workspace uses its own split, beside **Reset to defaults**.

**How scores work**, in the menu, shows the recipe, the workspace's split and a
worked example on one of your briefs. It is for reading only; anyone who can
change the split has a **Change** link to **Settings → Scoring**.

## Where the terms come from

Terms are the words and phrases the ranking pages share that are particular
to the topic, compared against everyday English. Each has a weight from 0.5 to
3.0 and a target range taken from the pages that use it.

The weight comes from TF-IDF: how often the ranking pages use the term (TF),
against how rare it is in everyday English (IDF). Target keywords and terms
you add count for at least 2.0. Page position and headings do not change a
term's weight. A brief built before builder 0.15.0 keeps its old weights until
you rebuild it, and a rebuild can move a draft's score by a few points.

The terms are sorted into essential, important and nice to have. Phrases that
only two pages use appear after them as a long tail. They carry the lowest
weight and prompt you without steering the score.

## AI search advice

Under the score is **AI search advice**: five plain checks on how easy your
draft is for an AI answer to quote. It is advice only. It gives no number, it
never changes the score, and changing the score split never changes it.

| Check | What it asks |
| --- | --- |
| **Answers first** | Does the opening paragraph answer the question on its own, in 10 to 60 words, before the first subheading? |
| **Sections** | Are there at least two H2 sections, each with text under it? |
| **Question headings** | Are a quarter of the subheadings, at least one, phrased as questions? |
| **Lists or tables** | Is there at least one list or table? |
| **Title and description** | Are the SEO title and meta description both a length in range? |

The row shows how many suggestions are open. Click it to see what each check
found and how to fix it. Like the score, it uses no language model and the
same draft always gets the same advice. It checks form, not meaning: a draft
can pass every check and still not answer the question well.

## Readability

Under the advice is **Readability**: how long your sentences run beside the
ranking pages. For example, "Your sentences average 24 words; ranking pages
14 to 19". It also gives the share of long sentences, those over 25 words. It
is a guide only and never changes the score.

The range is where the middle half of the ranking pages sit, so a few run
shorter or longer. A dot that is not filled in means your draft is outside
it. Click the row to see each ranking page's own figures. Only paragraphs are read:
headings, lists, quotes and tables are left out. A brief built before this
guide was added shows your figures with no range until you rebuild it from
**Pages**.

## Use it well

- Treat the score as a checklist of what you have not covered, not a goal in
  itself.
- If a term does not fit your piece, leave it out.
- If the pages in the brief look wrong, change them from **Pages**. The score
  is only as good as the pages it reads.

## The detail

The full method, with sources and the arithmetic, is written down for anyone
who wants to check it: [How OpenOptimize builds a brief and scores a draft](https://github.com/OpenOptimize/openoptimize/blob/main/docs/methodology/README.md).
It is also the page behind **How scores work** in the app, where the worked
example scores one of your own briefs with the split it was built with.
