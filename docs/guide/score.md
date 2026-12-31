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

![The Content score view: Coverage, Usage and Structure each as points of their share with a bar, the structure checks passed and still to do, and how the ranking pages score.](./images/score-breakdown.webp)

Briefs built before version 0.6 split the score 70, 20 and 10 and do not
score the SEO title or description. Each brief keeps the split and checks it
was built with, so its scores never change under it.

Word count is shown but carries no weight. Length targets only reward padding.

You can [set your own ranges](read-a-brief.md#set-your-own-targets) for
subheadings, paragraphs and images on a brief. The checks then use yours, and are
marked, because the score no longer compares with the ranking pages'.

## Changing the score split

This section is about the content score. The AI search score has its own split
below it in **Settings → Scoring** (70, 20 and 10 to start with). A change to that
one applies to every draft at once.

An owner or admin can change how the 100 points are split in **Settings**, in
**Scoring**. Members and viewers see the workspace's split on **How scores work**;
a guest sees a brief's split by opening its content score.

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
  When a brief's split isn't 65, 10 and 25, opening the content score gives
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

## AI search score

Beside the content score is a second one, the **AI search score**. It is also out of
100, and the two never affect each other. It asks how much of what AI answers
say is in your draft, and how easy the draft is to read and quote.

| Part | Points | What it asks |
| --- | ---: | --- |
| **Facts covered** | 70 | How many of the facts AI answers agree on does the draft cover? Facts that answer the question count three times. |
| **Answer up front** | 20 | Do the first 100 words answer the question, give something specific and skip the warm-up? |
| **Clear and quotable** | 10 | Do headings say what each section covers, are sections 300 words or fewer, and do sentences make sense on their own? |

It does not say whether your page is right, and it does not promise a ranking
or a citation. No one outside the AI companies knows how they choose what to
quote. What each check rests on is in
[the evidence](../methodology/ai-score-evidence.md).

### Check a draft

1. Open the **AI search score** and choose **Check the draft**. Your draft
   is saved first.
2. A small language model reads your draft and marks the facts it covers. It
   takes a few seconds. It never gives a number: fixed rules turn the marks
   into points.
3. Work down **What AI answers say**. Each open fact shows the points it is worth.

- **A line that disagrees.** If a line in your draft says something different from
  the AI answers, both are shown at the top. Find out which is right. If yours is,
  leave it.
- **Change a mark** the check got wrong. Your mark is kept, even after another
  check.
- **Skip** a fact that is not for this draft, such as a product you do not sell.
  It moves to **Skipped** at the bottom, where **Bring back** returns it. The
  score does not change: a skipped fact still counts as not covered.
- **Check again** after you edit. Until then the view says the marks are from an
  earlier version. The other two parts update as you type.
- **Say it in your own words.** Facts pasted from the list word for word do not
  count.
- **Ranking pages average** shows what the pages already ranking score, so you
  know what is normal for the keyword. It comes with a brief's first check, when
  at least three of those pages could be read.

The first check on a brief costs about 4 US cents and later ones about 1. It
needs a DataForSEO login. Owners, admins and members can start a check. Guests
and people with a share link see the result, and can change marks and skip facts
if they can edit the draft.

There is no score when the draft is not in English, or when AI answers agreed
on too few facts for a fair one.

### What leaves your install

When someone presses the button, and only then, lines from the draft go to
Google's Gemini through your DataForSEO account. OpenOptimize keeps the marks
and, with the draft, the lines each mark rests on. The next check replaces them.

### Tips

Under the score are tips with no points: use a list or table, split very long
paragraphs, replace vague claims with facts, phrase some subheadings as
questions, start with one title (H1) and keep headings in order, and keep the SEO title and description to
length. Only the ones worth changing are shown.

## Readability

**Readability**, under the scores, gives three goals. Each has a dot, filled in when
your draft meets it.

- **Reading grade.** The US school year that would find the draft easy to read,
  by the Flesch-Kincaid formula. It uses words a sentence and syllables a word.
  Syllables are counted by rule, so it can be out by a grade. English only.
- **Average sentence length**, in words.
- **Long sentences**: the share over 25 words.

Each goal is the top of the range the middle half of the ranking pages sit in.
Being easier to read than they are is never marked down. It is a guide only and
never changes a score. Click the row to see each ranking page's own figures. Only
paragraphs are read: headings, lists, quotes and tables are left out.

A brief built before 1.7.0 has no grade from its ranking pages, so that goal is a
general one, grade 9, until you rebuild the brief. A brief with no figures from its
pages at all uses general goals for all three.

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
