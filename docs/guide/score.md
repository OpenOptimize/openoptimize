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

A workspace owner can change how the 100 points are split in **Settings** in
the sidebar. Members can view the workspace's current split there, but only an
owner can change it.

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
- **Custom weights label.** Wherever a score is shown (the briefs list, editor
  panel, score explanation, shared writer view and **Scoring** screen), any
  brief whose split differs from 65, 10 and 25 is marked **Custom weights**.
  Hover over or focus the label to see the exact split used.

The **Scoring** screen starts its worked example at your workspace's split so
you can test changes against a real draft before updating **Settings**.

## Where the terms come from

Terms are the words and phrases the ranking pages share that are particular
to the topic, compared against everyday English. Each has a weight from 0.5 to
3.0 and a target range taken from the pages that use it. Page position does
not change a term's weight.

The terms are sorted into essential, important and nice to have. Phrases that
only two pages use appear after them as a long tail. They carry the lowest
weight and prompt you without steering the score.

## AI search readiness

Beside the score is a second dial, **AI search readiness**, out of 100. It
asks how easy your draft is for an AI answer to quote. It is separate: it
never changes the score, and changing the score split never changes it.

| Check | Points | What it asks |
| --- | ---: | --- |
| **Answers first** | 30 | Does the opening paragraph answer the question on its own, in 10 to 60 words, before the first subheading? |
| **Sections** | 25 | Are there at least two H2 sections, each with text under it? |
| **Question headings** | 15 | Are a quarter of the subheadings, at least one, phrased as questions? |
| **Lists or tables** | 15 | Is there at least one list or table? |
| **Title and description** | 15 | Are the SEO title and meta description both a length in range? |

Click the dial to see what each check found and how to fix it. The dial is
green from 80, yellow from 50 and orange below. Like the score, it uses no
language model and the same draft always gets the same result. It checks form,
not meaning: a draft can pass every check and still not answer the question
well.

## Use it well

- Treat the score as a checklist of what you have not covered, not a goal in
  itself.
- If a term does not fit your piece, leave it out.
- If the pages in the brief look wrong, change them from **Pages**. The score
  is only as good as the pages it reads.

## The detail

The full method, with sources and the arithmetic, is written down for anyone
who wants to check it: [How OpenOptimize builds a brief and scores a draft](https://github.com/OpenOptimize/openoptimize/blob/main/docs/methodology/README.md).
It is also the page behind the **Scoring** screen in the app, where the worked
example starts at your workspace's split and lets you try other splits on one
of your own briefs.
