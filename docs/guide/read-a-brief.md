---
title: Read a brief
description: The score, the target keywords, the terms and their ranges, structure checks, what AI answers say, the pages panel and the outline.
---

Open a brief and the editor shows your draft on the left and the brief on the
right. If the panel shows [Publishing](write.md#publishing) instead, choose
**Brief** at its top. Hide the brief panel with the button at its top, and bring it back the
same way.

In a narrow window the brief starts hidden and opens over the draft. Press
Escape or click the draft to close it. With a term or score explanation open,
the first Escape goes back to the list and the next closes the brief. The menu on
the left shrinks to icons.

## The scores

The panel opens with two scores out of 100, side by side.

The **content score** is the one the brief is built around. The marker on its
bar is the target, and the line under the number says how far you are from it.
Click it to see how it adds up from coverage, usage and structure. See
[How the score works](score.md).

The **AI search score** says how much of what AI answers say is in your draft.
The line under it says what to do next, such as "Not checked yet" or
"3 suggestions". Click it to check the draft and see the facts. See
[AI search score](score.md#ai-search-score). A brief with no facts from AI
answers has no AI search score, and its card says so.

To change the target, open the **⋯** menu above the brief and use the target
buttons. A new brief starts at 80. The menu also says when the brief was built,
which is the day its search results are from.

![The brief panel with a content score of 58 and an AI search score of 60, buttons for Instructions, Outline, Pages, Links, Compare and Readability, three target keywords with their counts, Do next actions, and the terms on All, NLP and Other tabs with a To do switch.](./images/brief-score-panel.webp)

Under the scores are buttons for the rest: [Instructions](share.md#instructions-for-the-writer),
[Outline](#outline), [Pages](#pages), [Links](write.md#link-to-your-other-pages),
[Compare](#compare) and [Readability](score.md#readability).

## Target keywords

The brief's main keyword comes first, then each "also cover" keyword it was
built with. Each shows how often your draft uses it against its range. Click
one to see which search it came from, how many pages are listed under it, and
its figures. The main keyword also shows its checks: in the title, in the
first 100 words, in the SEO title and in the meta description.

The keywords count toward the score like any term. They are listed apart, so
**Terms** holds only the coverage terms.

A keyword with no count says why. A brief built before keywords were kept as
terms needs a [rebuild](#rebuild-a-brief). A keyword you left out
can be used again from **Left out**. Either way, the main keyword's checks
still apply.

Each page is listed once, under the first keyword that found it. So an "also
cover" keyword shows how many pages its search added, not every page it
returned. With "also cover" keywords, the main keyword says how many pages are
listed under it: a page kept through a rebuild is listed there whichever search
found it.

## Do next

**Do next** lists the three actions that would add the most points. Each shows
its gain. Click one to see the term or check behind it.

## Terms

Terms are the words and phrases the ranking pages share. They are grouped by
how much they matter, and each shows how often your draft uses it against its
target range, for example `2/4–9`.

- **To do** hides the terms already in range.
- Hover a term for a one-line hint. Click it for its figures: how often you
  use it, the target, how many pages use it, its weight, and what to do next.
  Below are the ranking pages with their own counts, and what makes up the
  weight (TF and IDF).

A term is covered once your draft uses it as often as the bottom of its range.
Going over the top of the range costs a little, so use the range as a guide
rather than a goal.

![The term "downpipes" open in the brief panel: its Used, Target, Pages and Weight figures, Google's salience and type for it, and its uses on each ranking page. Its uses are highlighted in the draft.](./images/brief-term-evidence.webp)

### All terms in one table

The table button beside the **Terms** heading opens every term in one table, target
keywords included. It is for checking a brief rather than writing from it. Each
row has the term's group, its weight, how many pages use it, how many have it in
a heading, its usual uses, its target, your uses and where that stands.

**Usual uses** is how often the pages that use a term use it, as counted: from
the lower quartile to the second highest page, or to the highest when only one
or two pages use it. **Target** follows the same rule after adjusting for page
length, so the two can differ. The main keyword's target always starts at 1.

- Type in **Search terms** to narrow the list. It finds other spellings that
  count as a term too.
- Choose a column's name to sort by it, and again to turn the order around.
- **Copy** copies the rows shown, in the order shown, to paste into a
  spreadsheet.
- Choose a term to open its figures. **Back** returns to the table.

People with a share link have the table too.

![The All terms table over the editor: a search box, a Copy button, In the brief and Left out tabs, and a row for each term with its group, weight, pages, headings, usual uses, target, your uses and status.](./images/brief-all-terms.webp)

### Words the brief left out

**Left out**, at the top of the same table, lists the words on three or more of
the pages read that are not in your terms. Each has the number of pages using it
and the reason it was left out, such as "Everyday word" or "Ranked below the
limit". The **i** beside **Reason** says what each one means. The words most
likely to be useful come first, and everyday words last.

- Select the words you want and choose **Add terms**. They are all added in one
  rebuild, from the same pages, with no new search.
- A word of more than 120 characters is too long to be a term, so it has no checkbox.
- Terms you left out yourself are at the top. **Use again** brings one back at
  once, with no rebuild.
- Search finds a word or a reason, so "limit" lists the near misses.

A brief built before version 0.21.0 of the builder did not keep these words.
[Rebuild it](#rebuild-a-brief) to see them. People with a share link, or who can
only read, see the words and reasons and cannot add them.

### NLP and Other

If the install has a Google key, the terms have three tabs. **NLP** holds the
terms Google's Natural Language service also recognizes on the ranking pages.
**Other** holds the rest. **All** shows both. A term in **NLP** shows Google's
salience for it: how central Google reads the word as being to a page.

The link at the top of the **NLP** tab, such as **View all 24 entities**, lists every word Google recognized
on two or more pages, and any of your terms it recognized on one. A word that
is not a term has the reason beside it. Open one to add it as a term.

### Words from Google

If the install has a Google key, the list can include words Google recognizes
on at least three of the ranking pages that were not found otherwise. They
have an amount and a weight and count toward the score like any other term. A
few may not suit your piece: leave those out. See
[Google language data](install.md#google-language-data).

A brief built before the key was added has none until you rebuild it. **Pages**
says so, because rebuilding can change your draft's score.

### Leave a term out

If a term does not belong in your piece, open it and choose **Exclude term**, at the
bottom. It stops counting toward the score, and the other terms keep their
weights. Left-out terms are listed at the bottom under **Left out**. Click one
to use it again.

### Add your own term

Type a term into **Add a term** and choose **Add**. It is treated like an extra
keyword's term. Adding or removing one rebuilds the brief from the same pages,
with no new search. To take back a term you added, open it and choose
**Remove added term**.

## Structure

Structure checks sit in the score's working. They look at the title, the
opening, subheadings, paragraphs and images, and each says its target and
where your draft stands, such as "Paragraphs: 18 to 41 (this draft has 12)".
A check passes or fails. Word count is shown but never scored.

## Compare

**Compare** puts your draft beside the ranking pages: words, headings,
paragraphs, images and reading grade, each with your figure, the usual range and
whether yours is below, in or above it. **Scored** marks the figures the content
score checks. **Guide** marks the ones that never change it. A reading grade
under the range says "Easier", which is no fault.

![Compare in the brief panel: words, headings, paragraphs, images and reading grade, each with your figure and the usual range, then the same figures for each ranking page.](./images/brief-compare.webp)

Under that is every page the brief read, with the same figures and its own
score. Choose a column heading or **Search position** to sort by it, and again to
turn the order round.

Reading grade shows on English briefs only. A figure an older brief never
measured is left out until you [rebuild it](#rebuild-a-brief). When few of the
pages have any images there is no range for them, and they are not scored.

### Set your own targets

Sometimes your page has a reason to differ from the ranking pages. If you can
change the brief, choose **Set your own** beside words, headings, paragraphs or
images in **Compare**. Words take one goal. The others take a range.

- **A range you set is what the content score checks**, from that moment. No
  rebuild is needed, and a rebuild keeps it.
- **A word goal is a guide.** It takes the place of the pages' figure beside your
  word count and never moves the score.
- **If the ranking pages gave no range**, as for images when few have any,
  setting one adds the check. It counts as much as each of the other checks
  on the draft.
- **A changed target says "Set by you"** in Compare and in the content score, with
  what the ranking pages gave. People who can only read the brief, or who have a
  share link, see "Set for this brief".
- **Use the ranking pages' range** puts theirs back exactly.

A score against a range you set does not compare with the ranking pages'
scores, which stay against their own ranges.

## What AI answers say

When a brief is built, OpenOptimize asks ChatGPT and Gemini the keyword on
their own websites, and reads Google's AI Overview and AI Mode. Open **AI search
score**: **What AI answers say** lists the sentences that at least two of those answers said.
Each shows how many answers said it.

**How these facts were found** says what the question was, how many answers were wanted from
each engine, how many came back and when. Choose **3 answers** under a fact to see each
answer that said it: the engine, what it said, the pages it cited and the whole
answer. A cited page is one the answer pointed to. It may not be where the fact came
from. Words in quotation marks are the answer's own. A fact put together from parts of
an answer, such as a table row, says so. A brief built by an older version shows the
whole answers without picking out the words, until you rebuild it. Anyone with a share link can see all of this.

Answers that give nearly the same amount count too: "$4,500 to $9,000" can be
backed by an answer that said "$4,500 to $8,500". The one shown is always an
amount an answer gave.

The list is part of the **AI search score**. Choose **Check the draft** to have
the facts your draft covers marked for you, or mark them yourself. See
[AI search score](./score.md#ai-search-score).

Marks, and the facts you skip, are saved with the draft. They stay after a reload and are in a workspace
export. A writer with a share link that can edit the draft can change them too.
A view-only link shows them but cannot change them.

ChatGPT often guesses where its reader is, and Gemini could. If your keyword
names no city or state, a sentence about one that only they gave is left out.
A suburb or small town in your keyword may not be recognized, so add its city
or state to keep local facts.

A brief built before December 2026 may also list Perplexity and Claude. They
are no longer asked, so a rebuild leaves them out.

A brief built before AI answers were collected has no facts.
[Rebuild it](#rebuild-a-brief) to get them. If no two answers said the same thing,
the list says so. If an engine gave no usable answer when the brief was built, the
list names it, and the facts come from the others.

## Pages

**Pages** lists every result, selected if the brief read it, with each page's word
count and score. **Cited by** names the AI products whose answers link to that page.

Select or clear pages and choose **Rebuild brief**. The terms and ranges are worked
out again from exactly those pages. This makes no new search, takes a minute or
two, and keeps your draft. Top 10, Top 20 and All select pages in bulk. At least
three must stay selected. If a rebuild fails, the brief stays as it was.

**Add your own pages** takes the address of a page the search did not list, one a
line. See [Add your own pages](create-a-brief.md#add-your-own-pages). Added pages
stay in the list, selected or not. Rest the pointer on the **Pages** button to see how
many pages were read and how many of those you added.

![The Pages panel listing five ranking pages with checkboxes, word counts, scores and the AI products that cite them, Top 10, Top 20 and All buttons, a box for adding your own pages, and a Rebuild brief button.](./images/brief-pages.webp)

## Rebuild a brief

Choose **Rebuild brief** in the **⋯** menu above the brief to build
it again from the same pages. Do this after an upgrade to get the current terms
and AI facts in an older brief. **Pages** says when an older version built it.

A rebuild keeps your draft, but the scores can change. It uses the saved search,
pages and AI answers again, so it usually costs nothing. Anything no longer saved
is fetched again and paid for: a full set of AI answers is about 5 US cents. Words
from Google's language data, if you have a key, are saved the same way.

## Outline

**Outline** shows what the ranking pages cover and what searchers ask:

- **Questions from the search**, as listed in the search results.
- **Questions the pages answer**, from subheadings worded as questions.
- **Headings on each page**, in page order.

Use the **+** beside a line to add it to the end of your draft as a
subheading. Nothing in the outline is scored. It is there to help you plan.

If you may change the [instructions](share.md#instructions-for-the-writer), the
list button beside a line adds it there, under a **Cover these** heading, in the
order you pick. Lines already under that heading say **In the instructions** and
are not added twice. Edit, move or delete them like anything else you wrote.
A brief built before headings were kept asks you to rebuild it from **Pages**.

## Copy or download the brief

In the **⋯** menu above the brief, **Copy brief** puts the brief on your
clipboard as Markdown, and **Download brief (.md)** saves it as a file. Use it
to put the brief in a ticket, an email or another tool. Anyone who can see the
brief can do this, with a share link too.

It has the keyword and market, your instructions, the target keywords, the
terms and their ranges, the length, structure and keyword placement targets, the
questions from the search and what AI answers say. Terms and keywords you left
out and facts you marked **Ignore** are not in it. It does not include the draft or any score.

Next: [Find and manage briefs](manage-briefs.md).
