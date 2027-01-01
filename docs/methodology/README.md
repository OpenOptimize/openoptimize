# How OpenOptimize builds a brief and scores a draft

This is the written method. The code is the authority, and the two are kept in
step: a change to term selection or scoring updates this page and bumps a
version (see [Versions](#versions)).

- [What content scoring tools say about how they work](field-survey.md)
- [Papers and patents behind the method](literature.md)
- [Spike: running the AI fact matcher on the server](ai-match-spike.md)
- [Spike 3: a fact test set that can be trusted, and every matcher again](ai-match-spike-3.md)
- [Spike 4: ticks the app makes and the writer can overrule](ai-match-spike-4.md)
- [Trial: an AI search score in three groups](ai-score-trial.md)
- [Trial 2: a simpler AI search score](ai-score-simple-core.md)
- [AI search score: the evidence for each check](ai-score-evidence.md)

## What the score is, and is not

The score measures **how well a draft covers what the pages ranking for a
keyword have in common**. It is feedback for a writer: here is what readers of
those pages were told that your draft has not said yet.

It is not a prediction of rankings. The best published correlation between
any content score and position is about 0.3, every such study was run by a
vendor, and none controlled for links or authority
([field survey](field-survey.md#independent-evidence)). Matching the ranking
pages gets a draft to parity with them. It says nothing about accuracy,
originality or whether the page adds anything new.

Two properties are fixed:

- **Deterministic.** The same brief and the same draft always give the same
  score, in every browser and on the server. No model calls, no randomness.
  Building a brief can use Google's language data (step 5a), and what it said
  is saved with the brief.
- **Explainable.** Every term carries the evidence for why it is there: which
  pages use it, how often, what makes up its weight, and how its range was set.

## Building a brief

`backend/engine`, in Python. Builder version `0.21.0`.

### 1. Find the pages

One search request to DataForSEO for the keyword, country, language and
device. Since August 2026 Google wraps result links in a redirect that cannot
be decoded, so the request asks DataForSEO to resolve them, which adds about a
minute. OpenOptimize never asks Google to resolve them itself. Results are read in rank order until ten are readable. A result is
skipped, with the reason kept and shown, when it is:

- a video, social, forum or shop domain (it ranks for reasons other than its
  article text);
- a second result from a site already read;
- unreadable, or has fewer than 200 words of main content.

The search asks for the first 20 results. For some keywords those are mostly
one site's pages, videos and social posts. When fewer than eight of them are
readable, one more search asks for the first 50 and reading continues down
the list, up to 24 page fetches in all. A brief still needs at least three
readable pages.

**Also cover.** Any number of extra keywords can be given with the main one.
Each gets its own search (the first 20 results), run side by side with the
main one. After the main keyword's ten pages are read, each extra keyword
adds up to five readable pages of its own, by the same skip rules. A page
already read for an earlier keyword counts toward the five and is not read
or listed twice, so closely related keywords add few pages and distinct ones
add five each. A site is still read only once across the whole brief. The
cost is one search per keyword; there is no limit on how many.

Terms are then chosen across every page read (steps 3 to 6), so a term's
share of pages is its share of all of them. The main keyword's own pages
alone set the word range, the typical length that ranges are scaled to, and
the structure checks, so the brief stays a brief for the main keyword. The
keyword checks (title, opening, SEO title, meta description) look for the main
keyword only.

**Choosing the pages yourself.** With "Choose pages" switched on, the build
stops after the searches and lists each keyword's results, with the ones
above already selected. The brief then reads exactly the selected pages: at least
three, with no upper limit. The skip rules become notes beside each result
rather than rules: a second page from one site or a video can be selected on
purpose. No deeper search is made, and the pages left out are recorded as
"Not chosen". The build uses the same cached searches, so choosing costs no
further request. The main keyword's related searches are listed there too.
Any that are picked become "Also cover" keywords and are searched in the same
way, which costs one search each. The build then treats them as if they had
been given at the start.

**Adding your own pages.** Addresses can be added to the list, for a page the
search did not give (builder `0.21.0`, decision
[0104](../decisions/0104-pages-added-by-address.md)). An added page that is
selected counts like any other: its words join the term choice, the ranges, the
word range and the structure checks, as a page for the main keyword. It has no
place in the results, so its rank is 0, and it is marked as added. The goals
for the length of the SEO title and meta description leave it out, since they
come from what the search results show. For the added page's own score, its
`<title>` and meta description stand in for what a search would have shown.

**Changing the pages afterward.** A built brief lists every result under
"Pages", with the ones it read selected, each with its word count and its own
score. Selecting a different set and rebuilding works the brief out again from
exactly those pages, by the same rules as choosing them up front. It makes no
new search. The draft is kept and scored against the new brief. If the
rebuild cannot finish, the brief stays as it was and says why.

Competitors are weighted equally. Position is not a weight: with ten pages,
rank order is mostly authority and links, not wording.

### 2. Read each page

A plain HTTP request first, with Firecrawl as a fallback only when that fails
or returns too little text. Main content is extracted with trafilatura, which
drops navigation, footers, sidebars and comments, and is kept as typed blocks
(title, subheadings, paragraphs, list items). Every response is cached on disk.

Images in the main content are counted as well, each address once. They are
counted in a second pass of the same extractor: asking it for images in the
first pass changes which text it keeps on some pages, and the text a brief is
built from must not move. An image is kept as a block with no text, so its
description is never counted as words or as a use of a term. A caption under
an image is not read either, on a ranking page or in a draft.

A page reads the same way every time. The extractor keeps a count of every
passage it has seen while the program runs and drops one it meets a third
time; that count is cleared before each pass. Without that, a page read again
in the same worker (a rebuild, or the second read of a fresh fetch) lost
images and then text, and a passage shared by several ranking pages was
dropped from the later ones. Builder `0.5.1` fixed this: text is as a first
read always gave it, and image counts on a few pages are higher.

A line break inside a paragraph, heading, list item or table cell (`<br>`) is
kept as a new line. Before builder `0.5.2` the words either side of one were
joined ("flour", a break, "and" was read as "flourand"), so those words were
lost from the page's word count and from its terms. A candidate term does not
run across a line break. A brief built again with `0.5.2` can show slightly
different counts and ranges where the ranking pages use line breaks.

**Pages read thinly.** Each page's visible words are counted as well: all the
text a reader sees, without scripts, styles, the document head and anything
the page marks as hidden (the `hidden` attribute, `aria-hidden="true"`, or an
inline `display: none` or `visibility: hidden`). When the
extracted main content is under a tenth of that, the page is marked as read
thinly in the list of pages (`thin` on the brief's page entry), and nothing
else changes. The case behind this rule was a computer repair page with about
9,600 visible words, of which the extractor kept 318. About 8,000 were a
reviews widget, which the extractor is right to leave out; most of the rest
was a list of suburbs. So the extractor is not changed: the mark tells the
writer that the page's terms and counts may be missing much of what it says,
and they can clear it (builder `0.7.0`).

### 3. Collect candidate terms

Each page is tagged with spaCy's small English model. A candidate is a run of
one to four words that has the shape of a term:

- one word: a noun, verb or adjective that is not a stop word;
- two or three words: ending in a noun, starting with a noun, adjective or
  number, such as "room temperature" or "whole wheat flour";
- four words only as a plain name with no joining word inside, such as
  "gas hot water system";
- a verb phrase of the form "double in size".

Phrases never cross punctuation. Hyphenated compounds stay whole
("all-purpose flour"). Inflections are grouped by lemma, so "feed", "feeding"
and "fed" are one term with three variants. Because the tagger makes mistakes
on short text such as headings, each word takes the part of speech it has most
often across all the pages. It also reads a capitalized plural in a heading
("Repairs") as a name and leaves it plural, so a plural is folded into its
singular when both are candidates.

The tagger also reads many "-ing" and "-ed" words as verbs where they name or
describe a thing, so how the pages use each word settles it (builder `0.7.0`).
A word needs three uses for this:

- An "-ing" word that follows a singular noun, with no object after it ("the",
  "a", a pronoun or a number), on at least 40 percent of its uses ends a
  name there: "floor sanding", "pipe relining". A plural noun in front is
  doing the verb ("wasps flying") and does not count.
- An "-ing" or "-ed" word that sits right before a noun or adjective on at
  least 60 percent of its uses describes the noun there: "existing pipe",
  "damaged pipes", and past other describing words, "damaged old pipes". On
  its own it is not a term.
- Words that work as prepositions ("including", "depending", "following" and
  a few more) are never re-read.

Such a word keeps its own spelling as its lemma, so "existing pipe" is not
folded into "exist".

### 4. Keep the terms pages agree on

A candidate must appear on at least **three pages** (two when fewer than six
pages were readable). This is the strongest single filter. Importance by
agreement across documents is the common pattern across commercial tools and
has direct support in summarization research, where a phrase's document
frequency predicts whether human summarizers include it, with the same
threshold of three ([Gillick and Favre 2009](literature.md#5-document-frequency-consensus-and-coverage)).

Then noise is removed:

- **Everyday words.** Each word's rate on these pages is compared with its rate
  in general English (a list of the 10,000 most frequent words in Google
  Books, 2010 to 2019). The comparison is a smoothed ratio on a log scale,
  clipped to 0 to 1 and called *specificity*
  ([Kilgarriff's "simple maths"](literature.md#2-keyness-and-contrastive-statistics)).
  Uses are capped per page so one page cannot carry a word. A phrase needs
  one word at 0.4. This is what drops "need", "add" and "good idea".
- **Single words** are held to a higher bar than phrases, because a lone word
  is rarely something a writer can "cover". A single noun needs 0.45, or 0.65
  if it is an everyday word (more than 22 uses per million in general
  English: "type", "price", "property"). A single verb or adjective needs
  0.65, must not be an everyday word, and is never kept just for being a word
  of the keyword ("rid" in "how to get rid of a wasp nest"). A single word
  that is nearly always part of one phrase ("water" inside "hot water
  system", less than 30 percent of its uses elsewhere) is left to the phrase.
- **Place names on their own** are left out. Pages for local services each
  name the area they serve, so "sydney" or "queensland" shows up on many
  pages without being part of the topic. The list is
  `backend/engine/data/places.txt`. A place inside a longer phrase ("pipe
  relining sydney") is kept, and so is a place that is part of the keyword.
- **Pieces of longer names.** A phrase that usually sits next to another noun
  is a piece of something longer when it is mostly the *same* neighbor:
  "water system" nearly always follows "hot", so it is dropped. "Pest
  control" is followed by company, service, expert and so on, which makes it
  a term in its own right, so it stays. Since builder `0.7.0` a piece is kept
  when more than half the pages also use it on its own, neither followed nor
  preceded by such a word, or when it is part of a keyword and enough pages
  (three, or two for a small set) use it on its own. "hot water" is followed
  by "system" in most of its uses, but every page also uses it alone, so it
  stays for "hot water system installation cost". "water system" is part of
  that keyword too, but it never appears without "hot", so it is dropped.
- **Parts of longer terms.** A shorter term survives only if enough pages use
  it outside the longer terms that contain it (the idea behind
  [C-value](literature.md#3-automatic-term-recognition-and-nested-n-grams)).
- **Padded phrases.** A longer phrase that only adds an everyday word to a
  stronger term ("good wasp spray") is that term again and is dropped, unless
  the phrase is how the added word is mostly used ("paper wasps").
- **Competitor names.** A term that spells out part of a competitor's domain
  is dropped unless most pages use it.

Why not measure rarity within the ten pages? Because it is backward for this
job: it marks down exactly the terms every page uses. Step 5 uses TF-IDF with
rarity measured in general English instead.

### 5. Weigh them

Each kept term is weighed by TF-IDF (builder `0.15.0`, decision
[0075](../decisions/0075-tf-idf-weights.md)):

    TF     = average over every page read of (uses ÷ words on the page)
    IDF    = average over the term's words of ln(1,000,000 ÷ uses per million in general English)
    weight = 0.5 + 2.5 × √(TF × IDF ÷ the highest TF × IDF in the brief)

- **TF** uses the scorer's counts, the ones the brief shows. A page that never
  uses the term counts as nought, which favors terms the pages share. There is
  no cap per page, so one page that repeats a term many times can still lift it.
- **IDF** uses the same general English list as step 4. A word not on the list
  is taken to be half as common as the rarest word on it. The list has no
  numbers, so "24" in "24 hours" counts as a rare word. This is rarity by
  rate of use in outside text, not by number of documents, which is the
  textbook definition.
- **The highest value** is taken from the keyword and the terms that passed
  step 4. A term someone typed in counts toward it only if the pages share it
  anyway, and no weight goes above 3.0, so adding a term does not move the
  other weights. It can move a term near the edge into the next group.
- **The square root** spreads the terms out. TF × IDF falls away quickly after
  the first few terms, and without it most would sit near 0.5.

Weights are between 0.5 and 3.0. The top terms by TF × IDF are kept (60 by
default). The first quarter are **essential**,
the next 40 percent **important**, the rest **nice to have**.

**Google's language data.** See step 5a. It adds terms after this limit and
changes no other term's weight.

**The long tail.** When six or more pages were read, phrases that exactly
two pages use are listed after the main terms as a fourth tier, up to 20 of
them, most used first. Two pages is weak evidence, so the test is on the
words: it must be a phrase of two to four words ending in a noun, with at
least one word that is not everyday English and not a keyword word ("terracotta
tiles" passes, "whole thing" does not), and must not be a piece of a main
term or a main term with a word added. Long-tail terms always carry the
lowest weight, 0.5, whatever their TF-IDF, so they prompt the writer without
steering the score. Their range runs from one use to the page that uses the
phrase most.

**The keyword as a term.** The keyword is always kept, first in the list, as
an essential term with the usual weight or 2.0, whichever is higher, whatever
the pages say (builder `0.7.0`). Few pages repeat a keyword word for word
("computer repair cost" was on one page of ten), so its range starts at one
use. A keyword over four words can never be a candidate of its own, so its
longest part that three or more pages use is kept the same way, with its
usual range: for "hot water system installation cost", "hot water system
installation". Since such a keyword is never a candidate, its prevalence and
headings signals come from the scorer's count of it on the pages, like its
uses.

Both are found under any spelling the scorer counts as the same. Since
builder `0.7.1`, the three-page minimum for a long keyword's part counts pages
across equivalent spellings, such as "hot water system installation" and
"hot water systems installation". The final list combines terms that share a
scorer key, including requested phrases with no candidate on the pages. It
keeps the first name, the variants and any keyword or added status. The
scorer's counts supply the prevalence and headings signals for a combined
term. Before `0.7.0` the keyword was a term only when it passed the same
tests as any other phrase.

The top 60 can leave out a term that passes every test. "continuous flow"
was on five of ten pages for "hot water system installation cost" and was
never marked as a piece of a longer name; before builder `0.15.0` it ranked
69th, because both of its words are common in everyday English.

**"Also cover" keywords as terms.** Each extra keyword (step 1) is also kept
as a term at the head of the list, whatever the pages say, and is marked as
added. Its forms, signals and range come from the pages as for any term, and
its weight is the usual one or 2.0, whichever is higher. In the rare case
that no page uses the phrase, its weight is 2.0, it counts the phrase as
typed plus a plain singular or plural, and its range is one to two uses.

**Terms you add or leave out.** On a built brief a person can type in a term
of their own. It is kept exactly like an "also cover" keyword's term (head of
the list, marked as added, the same weight and range rules) but it is not a
keyword: it gets no search and adds no pages. Adding or removing one rebuilds
the brief from the same pages.

Any term can also be left out. A term left out is chosen as usual and then
set aside, so the scorer never sees it: it counts toward nothing, the other
terms keep their weights and ranges, and coverage and usage are shares of
the terms that remain. Bringing it back puts it where it was. Leaving a
term out takes effect at once and the saved draft is re-scored; the ranking
pages' own scores are worked out again at the next rebuild.

These shares are a product default, not a fitted model. They are shown per
term in the scoring explorer.

### 5a. Add words Google recognizes

Optional (builder `0.17.0`, decision
[0078](../decisions/0078-google-language-data.md)). It runs only when the
install has a Google key and the brief is in English. Without a key a brief is
the same as one built before, apart from its version.

The main text of each page read is sent to version 1 of Google's Natural
Language service, which lists the things it recognizes, what type each is, how
central each is to the page (*salience*, 0 to 1) and each mention. The draft is
never sent. Each reply is cached by the exact text sent, so a rebuild from the
same pages reads the same words and makes no new call.

A word becomes a term when all of these hold:

- Google finds it on at least **three pages**;
- it is used 22 times per million or less in general English, the same line as
  for everyday words in step 4, both as written and in its base form. A phrase is as rare as its rarest word;
- it is not a place, a competitor's name or a repeat of another term, by the
  rules in step 4. A word Google mostly reads as the name of a place counts as
  a place too;
- it is not a number, price, date, phone number or address.

One rule is looser. In step 4 a single word needs 30 percent of its uses
outside longer phrases. A word Google recognizes needs only to appear outside
its longer terms on enough pages. "Yeast" in sourdough pages is nearly always
"wild yeast", and is still worth a term.

An added word gets its spellings, range, weight and tier like any other term.
Added words come after the limit of 60 and never set the brief's highest
TF × IDF, so no other term is lost or weighed differently. The list is longer,
so a term near the edge of a tier can change tier, and the target for terms in
subheadings can rise. The scorer must also find an added word on three pages.

Every term Google recognizes is marked, including those found without it. The
brief also keeps the words that did not become terms, with the reason. Words
found on one page are counted but not listed.

If Google refuses the key, is over its limit or cannot be reached, the brief is
built without it and says so.

### 5b. Keep the words that were left out

From builder `0.21.0` a brief also keeps, in `dropped`, the words it did not
make terms ([decision 0102](../decisions/0102-left-out-words-are-kept.md)). It
is a record only. It is written after the terms are chosen, it changes no term,
weight or range, and the scorer is never given it.

A word is kept when the scorer finds it on at least **three of the pages read**,
counted with the spellings it would have as a term, so the figure is the one it
would show if someone added it. A word that is in the brief under any spelling,
one the person added and one they left out are not listed.

Each has one reason, the first it was dropped for:

| Reason | What it means |
| --- | --- |
| `limit` | It passed every check, and ranked below the limit of 60, or of 20 for the long tail. |
| `repeat` | A shorter or longer term already covers it (step 4). |
| `piece` | The pages nearly always use it inside a longer phrase. |
| `joined` | A phrase with a function word in the middle that fewer than half the pages write. |
| `few` | On enough pages, but as a term of its own on too few of them. "Rest" is often a verb. |
| `brand` | It matches a ranking site's name. |
| `place` | It is a place that is not in the keyword. |
| `keyword` | A describing or doing word that the keyword already has. |
| `common` | An everyday word or phrase. |
| `phrase` | A phrase Google recognized that is longer than a term can be, or has no shape of a name. |
| `shape` | Not a noun or a phrase ending in one, so never a candidate. |

A phrase that never had the shape of a term (step 3) is not listed: every pair
of neighboring words would be one. Google's words keep the reason from step 5a.

Words below the limit come first, then the rest, then everyday words and words
that are not nouns. Within each, they are in order of TF × IDF, as terms are.

### 6. Set target ranges

All counting is done by the scorer (below), not by Python, so a range and a
draft's count can never disagree about what a "use" is.

For each term, each page's count is scaled to the typical page length (the
median word count), with partial length normalization: `count × (median /
words)^0.75`. Among pages that use the term:

- the **bottom of the range** is the first quartile;
- the **top of the range** is the second-highest page.

The top is deliberately generous. Using the third quartile would flag a
quarter of the ranking pages themselves as overusing every term, and would
push writers to delete necessary repetition. Using the single highest page
lets one outlier set the limit.

Ranges are for a draft of typical length. They do not change as the draft
grows; a moving target is hard to write against.

### 7. Structure checks

Up to ten checks, each derived from the main keyword's pages. Six are on the
draft:

- the keyword's content words appear in the title;
- and in the first 100 words;
- the number of subheadings (second level and deeper) is in range;
- at least as many brief terms in subheadings as the first quartile;
- the number of paragraphs is in range;
- the number of images is in range.

Four are on the SEO title and meta description the writer enters beside the
draft:

- the keyword's content words appear in the SEO title;
- the SEO title's length in characters is in range;
- the keyword's content words appear in the meta description;
- the meta description's length is in range.

The three ranges are set the same way as a term's range (step 6): the bottom
is the first quartile of the pages and the top is the second-highest page.
With fewer than three pages the top is the highest. The counts are not scaled
for length: like the term ranges, they describe a draft of typical length.

| Count | What is counted |
| --- | --- |
| Subheadings | Headings of the second level and deeper. The title is not one. |
| Paragraphs | Paragraphs of body text. List items, quotes and table cells are not paragraphs. |
| Images | Images in the main content, each address once. Logos, navigation and footers are dropped with the rest of the page furniture. |

The scorer does the counting, for the pages and for the draft, so a range and
the number it is compared with are always counted the same way.

A range whose top is nought is left out: when the ranking pages have no images
to speak of, a brief does not check images. A range that starts at nought
reads "up to" its top, and only going over fails it.

The two length ranges come from the titles and descriptions the search
results showed for the main keyword's pages that were read, by the same rule:
first quartile to second-highest. The scorer measures them, as it measures the
draft's fields: outer space dropped, a run of space counted once, each
character once, with accents composed (NFC) so an "é" counts once however it
is typed. Only the main keyword's results count; an "also cover" keyword's
never set them. With fewer than three to go by, as in a brief read from
addresses, the ranges are the general guides of 30 to 60 characters for a
title and 120 to 160 for a description, and the brief marks them `general` so
the editor says where they came from. A rebuild keeps the title and
description of a chosen page from deeper in the results by reading the deeper
search from the cache; it never searches again to get them. The fields are
not the draft's text: no term is counted in them, and an empty field fails its
checks rather than borrowing the draft's title. Where the keyword leaves the
scorer no word to look for (a keyword token such as "$"), the keyword's own
words stand in, so an empty field never passes.

Each ranking page is scored with the title and description its search result
showed, as a draft is scored with its fields.

A check's weight is the points it is worth at the default split:

| Check | Points |
| --- | --- |
| Keyword in the title | 5 |
| The other checks on the draft | 5 shared: 1 each, or 1.25 each without an image check |
| Keyword in the SEO title | 6 |
| SEO title length | 3 |
| Keyword in the meta description | 3 |
| Meta description length | 3 |

So the draft's own checks are worth 10 points and the SEO title and meta
description 15 ([decision 0029](../decisions/0029-seo-title-and-description.md)).

Each check says its target and where the draft stands, for example
"Paragraphs: 18 to 41 (this draft has 12)".

A brief built before 0.6.0 has no checks on the SEO title or description, and
the 70/20/10 split. Its title counts as much as its other checks together, and
each other check 1. A brief built before 0.5.0 has four checks (title at three
times the others, opening, a least number of subheadings, terms in
subheadings). Each keeps what it was built with and scores exactly as it did,
whatever is in the fields.

Word count is reported as a range and a median. **It carries no weight.**
Google says it has no preferred word count, and length targets reward padding.

A person can set their own range for subheadings, paragraphs or images, and a word
goal ([decision 0097](../decisions/0097-own-targets.md)). The check is then scored
on their range by the same rule, and the brief keeps the ranking pages' range beside
it as `original`. Where the pages gave no range, the check is added with the weight of
each other check on the draft's body, and `original` is null. The word goal is
`words.goal` and carries no weight, like the rest of the word figures. The ranking
pages' own scores stay against their own ranges. A brief nobody changed holds none of
this and scores as it did.

### 8. Keep the outline

Each page that was read keeps its subheadings in the brief, in page order,
with their level (2 or 3; deeper levels are kept as 3, and the page title is
not one). The questions the search results list are kept too. The brief's
Outline view shows both, and picks out the subheadings worded as a question.

**None of it is scored.** It is there so a writer can see what the ranking
pages cover and plan a piece from it. The headings are shown as the pages
wrote them, so the odd one that is not about the topic comes through. See
[decision 0017](../decisions/0017-outline-is-evidence.md).

### 9. Collect facts from AI answers

For the AI search score, the brief keeps the facts AI engines give for the main
keyword, as people see them. From builder `0.12.0`, ChatGPT and Gemini are each asked
the keyword on their own websites, 6 times (3 before builder `0.14.0`), through
DataForSEO, and decide for themselves whether to search the web. Before that they were asked through their
APIs, and so were Perplexity and Claude, which are no longer asked. DataForSEO does not
say what kind of account it asks with, or exactly which model answers, so these
may not be exactly the answers a free user sees. Google's
AI Overview comes from the main keyword's search and AI Mode from one more
request. Every answer is cached, and a rebuild with the same settings pays
nothing more for answers already saved. A request that was paid for but failed
is remembered for a day, then asked again and paid for again. The brief records
what the answers cost.

Each answer is split into its sentences and list items, leaving out headings,
questions, lead-ins ending in a colon, page titles, links on a line of their own,
chat filler and anything under 4 or over 40 words. A summing-up opener such as
"Overall," is dropped and the rest kept. From builder `0.10.0`, a list item that
does not say what it is about is given the heading above it: "Touch dry: 6 to 8
hours" under "Oil-based paints" reads "Oil-based paints, touch dry: 6 to 8 hours".
Two
sentences say the same thing when at least half their content words match,
leaving out the keyword's own words, and never when they give different
quantities ("twice" and "2 times" are the same quantity, "2 or 3" and "3 or 4"
are not), or when one says not to. A sentence never joins a group in which
another sentence gives a different quantity or says the opposite. A sentence is
kept as a fact when at least 2 answers say it, and
the brief lists which answers and engines did. An engine that gave no usable answer is
named beside the facts, and the brief is built without it. The answers themselves are kept
too, with their citations and whether the engine searched the web.

From builder `0.18.0`, a remark about a product or other thing it does not name is given the
heading above it, less any award: "Excellent for driveways" under "Best overall: Acme Two"
reads "Acme Two: excellent for driveways". A remark opens with how good or suitable something is, or with an
amount and no verb, or has a label such as "Best for" or "Drawback". When no heading names the thing, the
remark is never a fact. Two remarks are the same only when they are about the same thing, and the thing's
name does not count as words in common. Two on one thing that share at least 60% of their words are one fact.
See [decision 0089](../decisions/0089-facts-name-their-product.md). From builder `0.19.0` the thing is also kept beside the
fact, as `about`, for the AI search score. From builder `0.21.0` each fact also keeps, as `quotes`, what
each answer said. Words are marked `exact` only when the answer holds them, with the heading they are `under` when
the fact was given one; anything else was put together from the answer and is shown as that. `unanswered` lists what
was asked and had no answer to give. A page in an answer's own list of sources is kept as one it cites, even when
DataForSEO's list leaves it out. Each answer keeps when it was given. All are there to check a fact by and change
no fact and no score.

From builder `0.16.0`, an offer to the reader ("If you tell me about the house, I can give a
closer estimate") or a prompt written for them ("... to help me fall asleep") is left out too.

From builder `0.13.0`, amounts that are close count as the same: two ranges that share at
least half of what they cover together, with neither end more than 1.5 times the other's (except
for temperatures);
one number inside a range whose top is at most twice its bottom, or no more than 10
degrees above it for a temperature; or a number and "at
least", "at most" or "up to" that number. Numbers with no unit must still be the same, and so must amounts
for different things or cases, such as a deck and a fence, or inside and outside. The fact shows an amount that one
of the answers gave. Amounts in a table ("Small potatoes" and "35 minutes" in one row)
or in a heading are read as claims, unless its heading, the line above it or its column calls it an example. A fact
that gives a better-backed one again, with the same or a close amount, is left out.

From builder `0.12.0`, a sentence from ChatGPT or Gemini that names a state, region
or larger city of the brief's country is left out when the keyword does not name that
place, as a website can guess where its reader is ("In Melbourne, ..."). It is kept when
it names three or more of them, or when AI Overview or AI Mode says much the same about the
same place. A true local fact that only the websites give can be lost this way, also when the
keyword names a suburb or town the list does not know. Source links, and forms that ask about the reader, are
taken out of the websites' answers before they are split.

From builder `0.10.0`, a fact must also read on its own. A bare list entry
("Weight of the chicken") or a sentence that points back at another ("This keeps
it moist") can back a fact but is never one. And no two facts contradict each
other. When answers disagree on an amount or on whether to do something, the
claim more answers back is kept, and neither is on a tie. When the same answer
gives two amounts and does not say what each is for, neither is kept, unless the
answers that give only one of them outnumber all that give the other.

**None of it is scored yet.** See decisions
[0043](../decisions/0043-ai-answer-facts.md),
[0067](../decisions/0067-facts-that-stand-alone.md) and
[0073](../decisions/0073-close-amounts-and-tables.md).

### 10. Measure the pages' sentences

From builder `0.9.0`, the scorer measures each read page's sentences the same
way it measures the draft's (see "Readability guide" below). Each page keeps
its figures in the brief as evidence: how many sentences, the average words a
sentence, the share over 25 words as a whole percent and, from builder
`0.20.0` on English briefs, the Flesch-Kincaid grade.

The brief's `reading` guide is the first to the third quartile of the main
keyword's pages, for the average, the long share and the grade, as for the word
guide, with halves rounded up. Pages with no sentences are left out, and
with fewer than three left the brief has no guide; "also cover" pages never
stand in. **It carries no weight.** See
[decision 0048](../decisions/0048-readability-guide.md).

## Scoring a draft

`packages/scorer`, in TypeScript. Scorer version `0.9.0`. This is the only
implementation. The editor runs it in the browser; the server runs the same
file under Node when a draft is saved; the brief builder calls it to count
terms in competitor pages.

### What counts as a use

Text is lower-cased, accents and apostrophes are removed, and words are split
on anything that is not a letter or digit. Plurals are folded ("starters"
counts as "starter"); nothing else is stemmed, so two different words are
never merged. Other forms count because the brief lists them as variants.
A phrase cannot match across sentence punctuation, a line break or between
blocks.

A line break in a draft (Shift+Enter) ends a word and a phrase, the same as
one on a ranking page. Before scorer `0.3.2` the words either side of a break
were read as one word, so a term next to a break was not counted and the word
count was one short. A draft with line breaks can score slightly differently
under `0.3.2`; a draft without any scores the same.

A table in a draft is read cell by cell. Each cell is one block: its words and
terms count like any other text, a phrase cannot run from one cell into the
next, and a cell is not a paragraph. This is how the brief builder reads a
table on a ranking page, so a draft and the pages it is compared with are
counted the same way. Tables arrived in scorer `0.3.1`; no draft could hold
one before, so earlier scores are unchanged.

### Seeing a term in the draft

The editor can mark each use of a term in the draft. The marks are not a
second opinion: the scorer finds the uses (`locate` in `packages/scorer`) with
the same matching that counts them, and the editor only draws what it is
given. The number of marks for a term is always the count in the brief panel.
A mark covers the words as written, so "starters" is marked whole even though
it counts as "starter". Finding where a term sits does not change any score,
so the scorer version did not change.

Different terms may overlap: "sourdough starter" counts for "sourdough
starter", "sourdough" and "starter". Variants of one term never double count.

### The arithmetic

For each term, with `count` uses and a range of `min` to `max`:

```
credit  = 0                                   if count = 0
        = 1                                   if count >= min
        = (count / (count + 2)) / (min / (min + 2))   otherwise

inRange = 1    if min <= count <= max
        = 0.5  if 0 < count < min, or count > max
        = 0    if count = 0
```

`credit` is a saturating curve of the BM25 family, rescaled so that reaching
the bottom of the range earns full credit. The first uses count most: with a
range starting at 7, one use earns 43 percent, three earn 77 percent.

```
coverage  = Σ weight × credit  / Σ weight
usage     = Σ weight × inRange / Σ weight
structure = Σ check weight for passed checks / Σ check weight
score     = round(100 × (0.65 × coverage + 0.10 × usage + 0.25 × structure))
```

A check passes or fails; there is no part credit. A range check passes when
`min <= count <= max`, where `count` is the draft's number of subheadings,
paragraphs or images, or the length of the SEO title or meta description.
Each check is worth

```
points = 100 × 0.25 × check weight / Σ check weight
```

and a new brief's weights add up to 25, so each weight is its points. A brief
lists its own checks and weights, and the scorer scores whatever the brief
lists.

The 65/10/25 split is the default and is stored in each brief. A workspace
owner or admin can choose a different split (from presets or any whole numbers
that add up to 100) in **Settings → Scoring**; new and rebuilt briefs store the workspace's
split at build time, while existing briefs keep the split they were built with
so scores never shift mid-draft. Briefs built before 0.6.0 keep 70/20/10. When a
brief's split differs from 65/10/25, opening the content score gives it as one
plain line of numbers, with no label
([decision 0038](../decisions/0038-workspace-score-split.md)). Going over a
range costs half of that term's usage share and nothing else: a warning, not
a punishment.

The curve uses only addition, multiplication and division. A logarithm would
look much the same, but JavaScript engines are not required to agree on the
last bit of `Math.log`, and "the same draft always gets the same score" has to
hold between a writer's browser and the server.

Each open item has a **gain**: the points it would add if fixed. Gains across
all open items sum exactly to the points missing from 100. "Do next" is the
list sorted by gain.

## AI search tips

A separate result from the same package, `readiness()`, shown under the AI search
score with no points. It reads the draft and the SEO title and meta description,
never either score, and neither score reads it.

| Tip | Passes when |
| --- | --- |
| There is a list or table | At least one list item or table. |
| Paragraphs are 120 words or fewer | No paragraph is over 120 words. |
| There are no vague claims | None of a short list of phrases, such as "cutting-edge" or "studies show" (English only). |
| A quarter of the subheadings are questions | A quarter of the subheadings (H2 to H6), at least one, are questions: a question mark (?, ？ or ؟) in any language, or a question word first in English. |
| The headings are in order | One H1, before any subheading, and an H2 before any H3. |
| The SEO title and meta description are the right length | Both lengths are in the brief's own ranges, or the general guides when it has none. |

Words are counted as everywhere else in the scorer. Tables and list items are
counted from the editor document, since the blocks alone cannot always tell
them apart. No language model, randomness or clock; the browser and the server
get the same result. Why these tips: [decision 0084](../decisions/0084-ai-score-screen.md).

## Readability guide

A third result from the same package, `reading()`, returned with every score
as `reading` and never part of it. It reads paragraphs only: headings, list
items, table cells and code are often not sentences, and a quote is read
differently in the editor and on a ranking page.

- A sentence ends at a line break, or at `.`, `!`, `?` or `…` (closing quotes
  and brackets kept with it) followed by a space and a word that does not
  start in lower case, past any quote, bracket or dash. So `3.5`, `example.com` and
  `e.g. the` stay in one sentence. A spaced ellipsis (`. . .`) is one mark.
  A full-width stop (`。！？`) ends one whatever follows it.
- Words are counted as the word count counts them, leaving out sentence
  marks and double quotes. A piece with no words is not a sentence.
- A long sentence has more than 25 words (`LONG_SENTENCE`).
- The grade, from scorer `0.10.0`, is Flesch-Kincaid: `0.39 × words a sentence +
  11.8 × syllables a word − 15.59`, never under 0. Syllables are counted from the
  groups of vowels in a word, with rules for silent endings, and a number or code
  counts as one. It is shown for English only.

The panel states each figure as a goal at the top of the pages' range: "Sentences
average 19 words or fewer". A draft under the range meets it. Where the brief has no
range, the goals are general ones: grade 9, 20 words and 25%
([decision 0092](../decisions/0092-checks-read-as-goals.md)).
Scorer `0.6.0` scores every draft exactly as `0.5.0` did; a test pins it. Why
these rules: [decision 0048](../decisions/0048-readability-guide.md).

## AI search score

A second score out of 100, in `packages/scorer/src/ai`. It never reads the content score, and the content score
never reads it. Why it is built this way: [decision 0074](../decisions/0074-ai-search-score.md). How it is shown:
[decision 0084](../decisions/0084-ai-score-screen.md). What each check rests on:
[the evidence](ai-score-evidence.md).

| Part | Points | From |
|---|---|---|
| Facts covered | 70 | The labels a small model gave each fact, and the writer's own choices |
| Answer up front | 20 | Fixed rules on the first 100 words |
| Clear and quotable | 10 | Fixed rules on headings, section length and sentences |

- **Facts covered** is the weight of the points covered over the weight of all points. Two facts are one
  point when they share at least 60% of the shorter one's main words, at least two of those are not in the keyword (one, for facts that
  give the amount asked for), and both or neither answer the question. Facts about products or other named things are one
  point only when every word of one name is in the other, for every fact in the point. The name's own words are then set aside, and one shared word is
  enough when that leaves only one. A point that answers the question weighs 3, any other 1.
- **The model gives no number.** It labels each fact covered, contradicted or missing and names the sentences that
  decide it. The scorer writes the requests, picking the sentences closest to each fact, and reads the replies. The server
  sends them when the writer asks, to one tested model ([decision 0077](../decisions/0077-ai-check.md)). A request that fails
  fails the check: it is never read as missing.
- **The writer's choice beats the label**, for the fact it was made on.
- **A contradiction earns nothing.** It is shown only while the sentence it names is still in the draft.
- **Pasted facts do not count.** When three or more facts of five words or more stand in the draft word for word, those
  facts earn nothing, and the model has to point at a sentence of the writer's own, about the fact, for any other to count. The writer can still mark one that was not pasted.
- **The ranking pages' average** is the mean of each part over up to five pages, checked as a draft is, then weighted by the
  workspace's split. Fewer than three pages give no average.
- **No score** is given for a language other than English, for fewer than 8 points, or before the first check. Nor is it given when too few
  points answer the question: fewer than 2 when it asks for an amount, or none when it does not.

A test holds the score to [trial 2's](ai-score-simple-core.md) drafts: thin ones average 29, good ones 78, mostly
wrong ones 44 and off-topic ones 14, and pasting the list adds at most 6 points.

## Internal link suggestions

Which pages of the writer's own site a draft could link to, and which of its words to link. In
`packages/scorer/src/links`, and never part of the content score, AI search advice or "Do next". The app does not
show it yet. Why it is built this way: [decision 0083](../decisions/0083-internal-link-suggestions.md), and
[0121](../decisions/0121-closest-words-to-link.md) for the closest words and target keywords. No AI is used.

**Which pages** (`linkTargets`). Each page's [profile](#site-index) is searched for the brief's terms, with the matcher
the score uses.

- A page's relevance is the weights of the terms it shares, added up. A term in the title, H1 or target keyword counts twice.
  It puts pages in order and is not a score out of anything.
- Left out: a page that shares no term, one with no profile, and the draft's own page.
- A tie goes to the shorter address, then the alphabet.

**Target keywords** are optional, as Search Console's searches are. One a person chose for the page, or its brief's keyword, is
read as another title. One that was only suggested is read as a search. A page whose own target keyword is the brief's is marked
as competing with the draft. A page that was not read is still left out.

**The words a page can be linked by.** Its target keyword, titles, headings, searches and terms, each cut to the part that names it:

- up to the first colon, dash, bracket or other break, without function words at the ends ("How to clean your gutters: a guide"
  gives "clean your gutters"), and a longer phrase than six words is not used;
- "in", "on" or "at" at the start stays ("in ground pools"), as does "in" or "on" at the end ("online check in"), and so does the end of a question ("Are gutter guards worth it?" gives
  "gutter guards worth it");
- nothing when that part ends at a period inside the title, as in "Veneers vs. Crowns" or "St. Kilda plumber", nor a lone word before a
  comma or slash: what comes before is half a name. The page's address usually has the rest;
- a question that needs its first word is kept whole ("How much do gutter guards cost?"). One with more after it, such as "Which is better:
  veneers or crowns?", needs a word of the brief's terms.
  So does any first part when a later one has such a word ("Save money: buy cast iron once");
- a start that more than one page's title or H1 has is a label, such as "Acme Roofing" in "Acme Roofing | Gutter guards" or "Case study"
  in "Case study: a bakery", so what follows it is used if it has a word of the brief's terms. A start that is itself a term of the brief stays.
  When it isn't one and the page's address has it too ("Oxford shirt - Navy blue" at `/oxford-shirt-navy-blue/`) only the whole name will do;
- a title or H1 that is the same on several pages only when the page has no other, or it is the home page, or it is a term of the brief;
- a word in capitals stays, such as "US" in "get a US visa", and so does "it" or "us" at the start of a phrase ("it support"). The draft
  has to have those function words in capitals. Other words match either way ("DIY kit" and "diy kits");
- never a name made only of everyday words or a number in a series, such as "get started", "what's on", "what we do", "before and after" or "step 2", unless it is a term of the brief;
- never one that starts with a unit, such as "cm cast iron skillet", which fits every size;
- a lone word only when it is all that is left of the title or H1, and a term of the brief;
- an H2 or a distinctive term only when it shares a main word (not "best", "cost" or "guide") with the first part of the page's title or H1, or its address, and no other page
  has it as a title, heading, search or address;
- never words that are the whole title, H1 or address of another page and not of this one: "emergency plumber" goes to the page called
  that, not to "Emergency plumber - Bondi";
- on the home page, no H2, term or search that has every main word of another page's whole name ("blocked drains in Brisbane", when a page is
  called "Blocked drains"), unless the home page's own name has them;
- an H2, term or search never when another page's title, H1 or address has it, however long, and the first part of this page's
  doesn't have it: "hot water systems"
  belongs to "Hot Water Systems Sydney", not to a home page that lists it;
- nor the first part of a longer title or H1, when another page's whole title, H1 or address starts with it: "Gutter cleaning, gutter guards and
  roof repairs" on a home page leaves "gutter cleaning" to the page about it;
- a search only when it has a word of this page's title, H1 or address or of the brief's
  terms, any label aside. A search with the site's own name in it, as its web address has it, is not used, unless that name is a term of the brief.

**Which words to link** (`suggestLinks`). Pages choose in order of relevance. Each takes the first that fits:

1. its longest phrase the draft uses, counted in words;
2. of the same length, by source: target keyword, title, H1, search, H2, address, distinctive term;
3. then in the profile's order: headings as the page has them, searches and terms best first.

Its link goes at the first free place the phrase is used, leaving a place that would split another listed page's name ("plumber in Newcastle" in
"emergency plumber in Newcastle") until no other is free.

Words are never part of a hyphenated word ("ground pools" in "in-ground pools"), a number ("500 liter tank" in
"2,500 liter tank") or an address typed as text, never either side of a dash, never part of a longer phrase that is another
listed page's name ("cast iron" in "cast iron skillet"), and never taken from the title, a subheading (unless asked for), code, an existing link or words already given
to another page. The same words never lead to two pages, wherever they appear (a contents list in the draft doesn't count), and are never offered as wording for
two. The matcher decides what counts as the same: plurals and, mostly, capitals don't matter, and a phrase can't cross
a period or any other mark the matcher stops at. So a name with one inside, such as "Node.js hosting", is never found whole.
Nor does "&" match "and": "Heating & Cooling" is not found in "heating and cooling".

Every other place the page's own words are free is listed too, in reading order. A phrase two pages share is listed for both
until one of them picks it or is linked by it. A place that would split another page's name is left out.

**The closest words** (from scorer `0.11.0`). A page with none of its own words in the draft is offered the uses of one brief term it shares: the one with
the most words in its first free place, then the most points. The term has two words or more that say something ("wi-fi" and "10 years" have one), is in the page's
title, H1 or target keyword, and is not the brief's own keyword. The parts of a title or H1 that pages with different titles share, and the site's name, don't count: "Contact us | Sydney Gutter
Guards" is not about gutter guards. The rules above for hyphens, headings, code and links hold. Words that are another listed page's name, or that lead to another page already, are left out.
Two pages may be offered the same words until one is linked. These are weaker, so they are kept apart.

**Words to try writing.** A page with nothing in the draft is given a few words to write, when its title has some that would fit in a sentence, or else its
H1. Never a search, target keyword, address, subheading or term. The rules are in `packages/scorer/src/links/wording.ts`, and why is in
[decision 0126](../decisions/0126-words-to-try-writing.md).

- Two to four words, in the title's order, from the part of it that names the page. A part that long is used whole ("Gutter specialists in Sydney").
  A longer one is cut only at a joining word, such as "and", "for" or "with": "Kiln drying and timber grading" gives "kiln drying".
  What comes before "and" has to end in "ing" or "s": "Stainless steel and glass balustrades" gives nothing. So does one with nowhere to cut. A lone word before "and" stays with what follows ("carpet and upholstery cleaning").
- "How to", "a guide to", a count before words such as "myths", "ways" or "tips" ("7 gutter guard myths", not "8 ball pool tables") and a year at the end are left off. So is a clause ("water tanks that last").
- Nothing when a cut would change the meaning: a title that starts with a joining word ("In ground pools for small backyards"), "step by step",
  "best ride on mowers for large lawns", "how to stop paint from peeling", two things compared with "vs", or anything with "without" or after "substitutes for".
- Nothing from a question or a sentence ("Do gutter guards work"), nor words that only describe the page ("Frequently asked questions").
- Never who or what the page is for, so what comes after "for" is used only when nothing else is said and it has an "-ing" word ("Tips for growing tomatoes"): "Dog beds for small homes" gives "dog beds", and never "small homes".
- Of two pieces, the one with a word of the brief's terms or keyword. When only the part left off has one, nothing: "Expert tips for house painting" isn't called "expert tips".
- Lower case, except for names: a word with a capital in a title that has few, a word the site's own titles and headings write with one mid-sentence,
  one in capitals ("DIY"), and a fixed list of places, brands and the like. A name none of these knows is put in lower case.
- Not the brief's own keyword, unless it is the whole name of the page, nor words with another page's name in them, or that another page's name starts with, nor with a phrase another page can be linked by while that page is neither linked nor dismissed.
  Two pages are never told to write the same words. Once written, those words can be a place for both to be checked, as a shared term is.

Once a paragraph has those words free the page is Close, with every place they are, unless a term of the brief with as many words is there.

Each page is then one of:

| State | Meaning |
|---|---|
| Suggested | The words, where they are, and where they came from |
| Close | The draft has none of its own words free, but has a term its title shares or the words it was given to try, and every place they are |
| Linked | The draft links to it already |
| No words | Worth a link, but the draft has none of its words free: none are there, or they are linked, taken or in a heading. It may have words to try writing |
| Dismissed | The writer turned it down, which frees its words for other pages. One of them can have its whole name, and still not part of it |

## Where OpenOptimize follows the field, and where it differs

| | The field | OpenOptimize |
|---|---|---|
| Corpus | The top 10 to 30 results | Same: the first ten readable results |
| Term importance | Agreement across pages, or TF-IDF among them | Agreement decides what is kept; TF-IDF against general English sets the weight |
| Ranges | From competitor average to the highest competitor | First quartile to second-highest, length-normalized: robust to one outlier |
| Score family | Either range-matching or capped coverage | Mostly capped coverage (65), some range-matching (10) |
| Word count | Often scored | Shown, never scored |
| Readability | Often scored, by a reading-grade formula | Reading grade and sentence length beside the pages' range, never scored |
| Headings, paragraphs, images | Benchmarks, a minor score input | Each a pass or fail range inside the structure part, about a point apiece |
| Title and meta description | Often checked with the headings; where a weight is disclosed, placement is about 15% | The keyword and the length of each, 15 points |
| Formula | Secret, with two exceptions | Published here and in the explorer |
| Determinism | Not stated; some use model calls | Guaranteed |
| Competitor selection | Often auto-picks the best-scoring pages | Reads in rank order; picking by score is circular |
| Brand names | Mostly left to the user to mute | Filtered against competitor domains |
| Topic-level judgment | Newer tools score topics with models | Not in the score. Planned as a separate, labeled layer |

Known weaknesses we share with the field: a score built from terms can be
raised by listing terms; the ranking pages may be wrong or thin; ten pages are
one sample of a result page that changes.

## Changes from the original design note

The project began from a design note written before this research. Where the
research or the first real briefs disagreed with it, the method changed:

1. **Coverage states.** The note scored each topic as missing, mentioned or
   substantively addressed, with a person or classifier confirming the last.
   That cannot be deterministic and automatic at once. Coverage is now a
   saturating function of use.
2. **Usage overlapped coverage.** The note's usage was "present without a
   repeat warning", which is nearly coverage again. Usage is now range
   membership, so the two parts measure different things: did you say it, and
   did you say it about as much as the pages do.
3. **Ranges.** The note used the interquartile range. The top of the range is
   now the second-highest page, for the reason given above, and counts are
   length-normalized, which the note did not cover.
4. **Term weighting.** The note warned that IDF on ten pages rewards junk and
   that plain document frequency rewards boilerplate, and proposed combining
   them. Confirmed: agreement across pages decides which terms are kept, and
   rarity is measured against outside English, not within the ten pages.
5. **Nested terms and brand names** were not covered; both are now handled.
6. **Embeddings, MMR and BM25 diagnostics** were proposed as optional. They
   are left out: a model whose output changes between versions conflicts with
   determinism, and evaluations find simple statistics a strong baseline for
   term extraction ([Hasan and Ng 2010](literature.md#4-keyphrase-extraction)).
7. **Kept from the note:** equal weighting of competitors, zero weight for
   word count, the 70/20/10 split (until builder 0.6.0, which moved to
   65/10/25 to score the SEO title and meta description), a pinned and versioned brief, one scorer
   shared by browser and server, and the claim boundary: coverage, not rank.

## Site index

A site's pages are read and each is given a **profile** (issue #259, decision
[0059](../decisions/0059-site-index.md)). [Internal link suggestions](#internal-link-suggestions)
match a draft against these profiles. Like a brief, a profile is deterministic: the
same pages and the same Search Console figures give the same profiles every run.
The rules are in
`backend/engine/profile.py`.

**Which pages.** Every page the site lists that its owner has not left out, has
been read, and is not marked. A page is marked, and has no profile, when it
asks not to be indexed (a robots meta tag, or an `X-Robots-Tag` header, for
every bot or for `OpenOptimizeBot`), did not answer 200, names another address
as its canonical, redirects to another page, or `robots.txt` keeps it out.

**Anchor phrases.** The phrases that could name the page, each with its source,
in this order: the title with the site's title ending taken off, the main
heading (H1), each H2, and the last part of its address as words
(`/cheap-flights.html` gives "cheap flights"; `/p/12345` gives nothing).
Phrases the scorer reads the same are one phrase with every source it came
from. A phrase over 120 characters is left out.

**Searches.** With Search Console figures (decision
[0072](../decisions/0072-search-console-and-pages.md)), the searches that show a
page in Google follow its own phrases, with the source `search`. They cover the 90
days up to the newest day held, for every address the page has been known by, in
all countries together. A search counts if it had a click or at least 10
impressions, has a letter in it, is no longer than 120 characters, and is not
someone looking for an address (`https:` or `www.`) or using a search operator such as
`site:`. The best 100 are read: most clicks first, then most impressions, then
the alphabet. Those the scorer reads the same become one, written the way that
ranked first, with clicks and impressions added up and position averaged by
impressions. The top 20 are kept. One the scorer reads the same as a phrase the page
already has joins that phrase, which keeps its own wording. Each carries its clicks,
impressions and position.

**Clicks and impressions.** The profile also holds the page's own totals over the
same 90 days, for ranking. They are Google's totals for the page, so they
include the rare searches Google doesn't name. They play no part in the content
score.

**The title ending.** The text after a title's last separator (` | `, ` - `,
` – `, ` — `, ` · `, ` :: `, ` » ` or ` / `), separator included. The ending
the most titles share is the site's, if at least two titles and 30% of titled
pages share it; a tie goes to the alphabetically first. The owner can set it.

**Distinctive terms.** Candidates are picked from each page on its own, in
Python, as a brief's are (step 3 above): noun phrases of up to four words,
not a fragment of a longer phrase, not a place name, and with at least one word
more specific than everyday English (the same specificity as step 5). The 40
the page uses most are kept. The scorer then keys and counts them: forms with
the same key are one term, and a term's uses are the ones the scorer counts on
the page. Each term is weighed against the site:

    weight = uses × ln(1 + pages in the site ÷ pages the term is on)

A term on more than half the pages of a site of four or more pages is the
site's own, such as its name, and is left out. The ten heaviest terms are the
page's; ties go to the alphabetically first key. Weights are rounded to six
decimal places, so the order never depends on floating-point noise.

**What is kept between runs.** A page keeps its candidates and counts until its
text, the title ending or the profile version changes, so a run over an
unchanged site only weighs the terms again.

**Version.** Every profile records `version` (`PROFILE_VERSION` in
`engine/profile.py`, now 2). It changes whenever the same pages could give a
different profile. Version 2 added searches, clicks and impressions; what is taken
from the page's own text is unchanged.

## Links between a site's pages

Kept as pages are read (decision [0205](../decisions/0205-links-between-a-sites-pages.md)). No AI, and no
part of any score. A link is **in the text** when no menu, header, footer or sidebar element is around it
and it is part of the page's main text (`backend/engine/pagefacts.py`). It is **broken** when its address
answers 404 or 410, and **goes through a redirect** when the address sends the reader on before answering.
An address inside the site that was not asked for, because the site's rules leave it out, is **not checked**.

## Pages that could link to a page

A title or H1 that other pages have too is not used (the home page keeps the site's name), and one
word alone is used only as a chosen target keyword. Linked text is matched as whole words.

For a page of a site, or a draft, the scorer lists the pages that already write its name and do not link to it
(decision [0208](../decisions/0208-pages-that-should-link-here.md), `packages/scorer/src/links/inbound.ts`,
from scorer `0.12.0`). No AI, and no part of any score.

- **The names looked for** are the page's target keyword, its title, its main heading, its address and a search it
  is found for, chosen as for [link suggestions](#internal-link-suggestions). Subheadings and distinctive terms are
  left out, as they may be about anything. A draft uses its own title and the brief's keyword.
- **A page is listed** when its main text writes one of them, matched as in the editor, outside words that are
  already a link. A page that links to it in its text is left out, as is the page itself.
- **Each shows** the words as written there, their sentence and what they match. Pages are ordered by impressions
  over the last three months, for those who may see them.
- **It covers the pages read.** A page not read yet cannot be listed, and the list says how many were looked at.

## Versions

- `schema` in a brief: the shape of the brief. Changes when fields change.
- `builder`: how terms are chosen. Changes when the same pages could produce a
  different brief.
- `profile` in a page's profile: how a site's pages are profiled (see
  [Site index](#site-index)).
- `scorer`: how a draft is scored. Changes when the same brief and draft could
  produce a different score, or when the package returns a new result (0.5.0
  added AI search advice, 0.6.0 the readability guide, 0.7.0 the AI search
  score, 0.8.0 internal link suggestions, 0.9.0 AI points told apart by product and
  0.12.0 pages that could link to a page, each leaving the content score as it was).

Every brief records its builder version and every saved score its scorer
version, so an old score can always be explained by the code that made it.
