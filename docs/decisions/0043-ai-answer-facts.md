# 0043: Facts from AI answers, split locally

**Status:** accepted (2026-12-19), amended 2026-12-23: ChatGPT's answers come from its website, not from `gpt-6-luna` (see "ChatGPT's answers come from its website" below)

## Context

The AI search score will check a draft against the facts that AI engines give
for its keyword. The facts are taken once, when the brief is built, so the live
score never calls an AI service. Five things had to be settled: which answers
to collect, how to pay for them, how to turn answers into facts, which facts to
keep, and where they live.

Answers to the same question vary from one ask to the next. A test of a few
answers showed a stable core of claims and a noisy edge that changed every
time, so one answer per engine is not enough to tell the two apart.

## Decision

- **Answers.** Each of ChatGPT, Perplexity, Gemini and Claude is asked the
  main keyword 3 times through DataForSEO, using the
  DataForSEO account that already pays for searches, so nobody needs a key for
  an AI service. ChatGPT is asked on its own website. The others are asked
  through DataForSEO's LLM responses endpoint, with small models: `sonar`,
  `gemini-3.5-flash-lite` and `claude-haiku-4-5`. Web search is asked for wherever
  DataForSEO offers it, and pointed at the brief's country where the engine
  allows it: the engines people use answer from the web, and the maintainer
  chose to keep it on by default despite the cost. `OPENOPTIMIZE_AI_WEB_SEARCH=false`
  turns it off for Gemini and Claude; ChatGPT's website decides for itself. Perplexity's Sonar models
  search by default, and the request has no switch for it, though a response
  can still say it did not search. Google's AI Overview comes from
  the main keyword's search, which now asks DataForSEO to wait for an overview
  that loads late ($0.002 more, refunded when there is none, or when Google's overview did not load late). A search already
  in the cache from before, or made first for an "also cover" keyword, was
  made without that wait and is not made again, so it may have no overview.
  "Also cover" keywords get no answers.
- **AI Mode is one more request.** The issue expected AI Mode's answer in the
  search already made, but DataForSEO serves it from its own endpoint, so it
  costs one more request ($0.004). This departs from the issue and is the
  maintainer's to keep or drop.
- **Cost and cache.** Every answer is cached under `.cache/` and written to
  the spend tally, like a search. The cache key holds the whole request
  (model, web search settings, country), so changing a setting asks again. A
  brief built again reads the cache and pays nothing. The brief records what
  all 13 requests cost (`ai.cost`, US dollars), counting those that gave no
  answer. The AI Overview's surcharge on the main search ($0.002, refunded when there is none, or when Google's overview did not load late) is counted with the search, not in `ai.cost`. DataForSEO charges $0.0006 a request plus what the engine charges,
  and web search is charged on top at the engine's own rate, so the cost
  depends mostly on web search. Measured on 19 December 2026 with web search
  asked for, one answer cost US$0.027 from ChatGPT (then `gpt-4o-mini`), US$0.026 from Claude and
  US$0.006 from Perplexity, which all searched, and US$0.003 from Gemini,
  which chose not to; AI Mode, a separate request, cost US$0.004:
  about US$0.19 a brief for three of each. That was low, since Gemini costs
  more when it searches; the measured cost is below. Gemini decides for itself whether
  to search (DataForSEO does not accept `force_web_search` for it) and did
  not that time, so its cost can rise. Each sample records whether its
  engine searched.
- **ChatGPT's answers come from its website** (amended 2026-12-23, builder
  `0.12.0`). A writer wants to know what people are told, and an API model
  is not what people use. DataForSEO's LLM Scraper asks ChatGPT's website
  and returns the page's answer. It is a live request for the brief's country
  and language, and searching is not forced, since a person who types the
  keyword does not force it.
  - *What it is not.* DataForSEO does not say what kind of account asks, or
    whether it is signed in, and names the model only as loosely as "gpt-6".
    So this is ChatGPT's website as DataForSEO sees it. We do not claim it is
    exactly what a free user sees.
  - *Why it was worth changing.* Compared on ten Australian keywords, three
    asks each: the website's answers were more than twice as long as `gpt-6-luna`'s
    (a median of 294 words against 118) and the ten briefs had 278 facts
    against 243. On five of the keywords, briefs with the website's answers
    kept 103 of the 112 facts they had with `gpt-6-luna`; asking `gpt-6-luna`
    again kept 104, so nearly all of the difference is the usual change from one ask to
    the next. It searched for 15 of its 30 answers.
  - *Cost.* A flat US$0.004 an answer, whether or not it searches, against
    about US$0.011.
  - *Time limit.* 120 seconds, the longest DataForSEO says a live request can
    take. The slowest of ten took 26 seconds, and the median was 15. The other
    engines may take 150, so ChatGPT never makes a build wait longer than it
    already could.
  - *No fallback to `gpt-6-luna`.* When the website gives nothing, the brief
    is built without ChatGPT and the facts panel names it. None of the 45
    unforced requests made for the comparison failed, and the website is offered for every
    country and language a brief can be for. A fallback would put two
    different sources under one name, so a brief's facts would depend on
    which happened to answer, and it would cost more. Four other engines
    remain. If failures turn out to be common, this is the thing to revisit.
  - *Reading the page.* Only its text and tables are read; adverts, products,
    pictures and local businesses are not. Source links stuck to sentences,
    lines that only list sources, and Markdown's backslashes are taken out. So
    are the forms ChatGPT sometimes adds about the reader: a question
    followed only by short options ("How many people live in your home?", "3 to 4
    people"). A real question and answer whose answers are all short and
    without a full stop would be lost with them. The reply has no field for
    searching, so an answer counts as searched when it comes with sources,
    results or search queries.
- **Places ChatGPT guesses** (added 2026-12-23). The website answers as if it
  knew where the reader is: for keywords that name no place, 6 of 18 answers
  named an Australian city or state ("In Melbourne, ..."). A sentence from
  ChatGPT that names a state, region or larger city of the brief's country,
  itself or in a heading above it, is set aside: it is not a fact and does not
  back one. A place in the answer's own title does not count against its
  sections: "Solar battery costs in Sydney" can still have a section on the
  national rebate. There are two exceptions. A place the keyword names is kept, with
  the rest of its state, so "gutter cleaning Geelong" keeps "Victoria". And
  a sentence is kept when another engine says much the same about the same place, as
  then it is about the topic. The other engines do not guess, so nothing of
  theirs is set aside. The names are a fixed list, `backend/engine/data/areas.json`.
  - *What it can wrongly drop.* A true local fact that only ChatGPT gives,
    such as one state's rebate, when the keyword names no place. A general
    sentence right under a title, or in a section, that names the guessed place. A sentence
    using a listed name for something else ("a Newcastle jersey"); names
    that are everyday words ("Reading", "Orange") count only after a word
    such as "in".
  - *What it misses.* A suburb or small town not on the list, and advice that
    rests on the guess without naming it ("before the summer storms").
  - On the ten keywords it changed no facts, because ChatGPT guesses a
    different place each time and a fact needs two answers. When search was forced it removed one ("Imagine you buy an
    investment property in Perth.").
- **`gpt-6-luna`, used for builder `0.11.0` only** (2026-12-23). OpenAI shuts `gpt-4o-mini` down
  on 14 January 2027 and names `gpt-6-luna` as its replacement. DataForSEO
  lists it with web search. It is also the cheapest small model with no
  shutdown date: `gpt-4.1` and `gpt-4.1-mini` go the same day, `gpt-5.4-nano` on 1 April
  2027, and `gpt-5.6-luna` and `gpt-5.4-mini` charge more for each token.
  It is a reasoning model, and DataForSEO does not support `force_web_search`
  on those, so it decides for itself whether to search, as Gemini
  does. Every other ChatGPT model DataForSEO will still list is one too, so
  keeping the forced search was not an option. Measured on 23 December 2026,
  one ask each of five keywords: four searched and cost US$0.012 each, and one
  ("sourdough starter") answered from memory for US$0.001. Those asks did not
  set a country. One more, for "how to clean gutters" with Australia set, was
  accepted, searched for Australian pages and cost US$0.012.
- **What a brief's answers cost** (measured 2026-12-23). With ChatGPT's
  website, about US$0.15 a brief on average, from US$0.11 to US$0.20: the measured
  costs of ten keywords, with ChatGPT's three answers at US$0.004 each. The
  budget's estimate stays at US$0.25: the dearest answer seen from each
  engine, three times over, comes to US$0.21. Before that, with `gpt-6-luna`, all 13 requests for
  each of ten keywords, with Australia set, cost US$0.17 a brief on average,
  from US$0.11 to US$0.24. An answer averaged US$0.025 from Claude, US$0.014
  from Gemini, US$0.011 from ChatGPT and US$0.006 from Perplexity. Gemini
  searched for 19 of its 30 answers and cost US$0.020 when it did, against
  US$0.002 when it did not. With `gpt-4o-mini` the same briefs would have cost
  about US$0.22 (estimated from its price above).
- **Answers already saved.** Those from `gpt-4o-mini` and `gpt-6-luna` stay in the cache but are not used again,
  as the whole request is in the key: the first rebuild of an older brief asks ChatGPT
  three more times (US$0.012) and reads the other engines' answers from
  the cache. Briefs already built keep the answers they have.
- **A model that is gone.** DataForSEO refuses a model it no longer lists with
  status 40501, at no charge (seen with `gpt-4.1-nano`, which OpenAI has
  retired). That is a refusal of what was asked, so it is remembered for a day
  and the brief is built without that engine. What DataForSEO does between
  OpenAI's shutdown and taking the model off its list is not known; any
  refusal is handled as below. The facts panel names an engine
  that gave no usable answer, whatever the reason: a reply with no text is
  listed as a failure too, which matters for a page with no answer on it. AI Mode having no answer is normal for some
  searches, so that is not listed.
- **Failures.** A failed request is listed in the brief with DataForSEO's
  status code only: its own message can speak of the account, and briefs are
  shared with writers. One DataForSEO
  refused for what was asked (a field it does not accept, a country AI Mode
  is not offered in) is remembered for a day and not asked again meanwhile;
  so is one DataForSEO charged for, one paid for but not saved, and one
  whose reply was lost after it was sent (it may have been charged); any
  other is asked again on the next build. An unexpected reply is listed
  as a failure and the brief is built without it, and so is a reply with no
  list of items. A saved answer that cannot be read is listed as a failure
  and not bought again: it was paid for, and buying it on every build would
  pay each time. Delete it from `.cache/` to ask again. If the cache cannot be
  locked, nothing is asked. The answers are asked for while the pages are read, so
  a build that fails part-way has already paid for some of them; they are
  cached, and a retry does not pay for them again. A country the search does
  not offer stops the build before anything is asked. Two builds of the same
  keyword at once never buy the same answer or search: buying one holds a
  lock in the cache folder, and the second build reads what the first bought.
  A failed search, or a failed check that the brief is still wanted (in a
  search or in any one answer), stops the answers at once, not after the
  other searches finish, and no other search starts once one has failed,
  whatever order the finished searches are seen in. A search whose reply was lost after sending, or that
  was paid for but could not be saved, is noted for ten minutes, so a build
  waiting on it does not buy it again; a search DataForSEO charged for but
  failed, or sent a reply that was not DataForSEO's own (a gateway error),
  is counted in the spend tally and noted the same way; an AI answer in
  that state is remembered for a day. Google's wrapped result links are
  sent to the converter as `goto_urls`, and a refused conversion is tried
  again on the next build rather than cached as empty; one whose reply was
  lost, or that was paid for but not saved, is noted for ten minutes too.
  Conversions cached before this change are kept only when they found
  something, since an empty one may be a refusal of the old request.
  Before an answer or a search is paid for, a note that it is being bought
  is saved; it is removed once the result is saved, or when the request
  plainly never reached DataForSEO. If the note cannot be saved, nothing is
  bought. So a full disk or a crash after paying never leads straight to
  paying again. A search that finished with only part of its results
  (DataForSEO's status 40106) is used and cached. Searches of keywords
  with "+" or "%" cached before they were escaped are searched again once.
  When a search fails, the build reports that failure, not a search it
  stopped as a result. A search waiting on the check that its brief is
  still wanted checks again afterwards that no other search has failed.
  The link converter is noted before paying in the same way. A build that
  finds another build's note waits for that build under the lock, so it
  gets the answer once it is saved. A search reply that can't be read is
  not saved, and its note stays, since it was paid for. Whether the
  build still wants it is checked again after the note is written, just
  before paying. A note of a paid answer that can no longer be read is
  treated as the note itself, until it would have lapsed. Keywords
  are sent to Google's endpoints with "+" and "%" escaped, as DataForSEO
  asks, so "c++" is not read as "c  ". Once a build fails, or
  its brief is deleted, no more answers are bought for it. Without DataForSEO
  keys, only answers already in the cache are used.
- **Facts are split locally, not by a model.** The other option was to send
  the answers back to an engine with an extraction prompt, which gives cleaner
  single claims. DataForSEO caps every prompt and message at 500 characters,
  and the answers (up to 14, from 13 requests and the AI Overview) run to
  several thousand, so they cannot be sent together. One call per answer could not see which claims the answers share,
  and would add a model's own variation to every brief. Instead, each answer is
  split into its sentences and list items. Headings, questions, lead-ins
  ending in a colon, table rows, chat filler ("I hope this helps"), and
  sentences under 4 or over 40 words are left out.
- **A fact is something two answers say.** Two sentences say the same thing
  when their content words, less stop words, a few words found in nearly any
  advice ("need", "use") and the keyword's own words, overlap by at least half
  (Dice coefficient). One word in common counts only when a sentence has only
  one to give. Sentences that give different quantities ("twice a year" and
  "three or four times a year") never match, and a sentence never joins a
  group in which any sentence gives a different quantity. A number in words
  and in digits ("twice", "2 times") is the same quantity; "2 or 3" and
  "3 or 4" are not. A quantity is compared with what it counts and the words
  after it: "2 weeks" is not "2 months", and "5 litres for the deck" is not
  "5 litres for the fence", nor "for the wooden deck" "for the wooden
  fence": each amount is tied to the words after it, up to the next amount,
  so "5 litres to the deck and 10 to the fence" is not the same sentence
  with the amounts swapped. The first amount is also tied to the two words
  before it, so "the deck needs 5 litres" is not "the fence needs 5
  litres". "½" and "¼" are compared as 0.5 and 0.25, keeping a minus sign.
  A range ("between 2 and 4", "2 to 4", "2–4") is not a choice of two ("2 or 4").
  "≥ 20" reads as "at least 20", "< 5" as "less than 5", and so on, and
  "no more than" as "at most". "m²" and "m³" are different units. When the
  same answers say two close claims, each is a fact. Engines are asked the
  keyword as typed, case and all.
  An amount's words before and after it are kept apart, so "sand the deck,
  then 5 litres on the fence" is not the same as the deck and fence swapped.
  The words a "not" applies to keep their order: "do not replace copper
  with aluminium" is not "do not replace aluminium with copper". "At least 5", "more
  than 5", "at most 5" and "less than 5" are all different. A currency or percentage stays with its number
  ("$250" is not "€250"). A sentence that says not to ("never", "don't", "avoid")
  never matches one that says to, nor one whose "not" is about something
  else: a "not" is compared with the next three words it governs, so "do
  not mix bleach with vinegar" is not "do not mix bleach with ammonia", and neither do sentences that differ only
  by a common opposite ("safe" and "unsafe", "required" and "optional"). A
  minus sign stays with its number. A fact's text never gives a quantity
  only one answer gave: the group's text is taken from sentences whose
  quantities at least two answers give, or that give none. Google's
  answer text is built from its answer parts, leaving out adverts; its
  whole-answer text is used only when the parts hold none and there was no
  advert, and an overview Google puts inside its knowledge panel is
  used when there is no other. A sentence is kept as a fact when at least 2
  answers back it. A supporting sentence may leave out up to a third of
  the fact's content words; for a fact of one or two content words, it
  must contain all of them. The fact's text is the sentence in its group that
  the most answers back, then the one most like the others, then the
  shorter, and only the answers that back it are credited. A fact that
  gives an amount is backed only by answers that give the same amount. Requiring every
  word would leave real answers with no facts at all: answers that agree
  rarely use quite the same words. Answers are read in a fixed
  order, so the same answers always give the same facts.
- **Stored in the brief.** The brief's `ai` section holds the facts (each with
  the answers that gave it and their engines), every answer with its model,
  citations, cost and whether it searched the web, and any
  requests that failed. It is evidence only: nothing scores against it yet,
  and it is left out of what is sent to the scorer, on the server and in the
  editor. Builder version `0.8.0`.
- **The sample brief** has its own invented answers, handed to the builder
  directly. They never go into the cache, so a real brief for the same
  keyword never finds them, and they cost nothing.

## Consequences

- Facts cost about US$0.15 a brief with web search on (see above). A
  rebuild with the same settings pays nothing more for answers already
  saved.
- Splitting is free, fast and repeatable, but rougher than a model's
  extraction: a long sentence holding two claims stays one fact, and two
  answers that say the same thing in very different words count as two
  sentences, each seen once. The matcher (#206) labels each fact against a
  draft with its own models, so a fact worded loosely here can still be found.
- Known limits of grouping by shared words. Each rule above closes a case
  that was found, but the method cannot understand a sentence, so others
  remain. Among those known:
  - Two close claims that differ by one word in four ("pat dry with paper
    towels", "pat dry with cotton towels") count as one, so the second is
    lost. Keeping them apart was tried: on the recorded answers it nearly
    doubled the facts with near-repeats of each other, so it was not kept.
  - An answer missing a third of a fact's words still backs it, so it can be
    credited with a fact that says a little more than it did ("clean and dry
    the tiles" backed by "dry the tiles").
  - What an amount is for is read from the words near it. A subject far from
    its amount, or a later amount's subject, is not seen.
  - A "not" is compared with the three words after it, so a "not" whose
    meaning depends on words further on can be misread.
  - Opposites are a fixed list of common pairs. Others ("wet" and "dry") are
    not known.
  - Units are compared as words, so "5 litres" and "5000 millilitres" are
    different amounts, and "5 L" and "5 litres" are too.
  - Two sentences that say the same thing in quite different words are not
    matched, and two that share their words but differ in meaning in a way
    none of the rules catches can be.
  When one of these matters, the fix is a narrower rule with its own test,
  or a model-based extraction, which the 500-character prompt cap rules out
  for now (see Context).
- The models, the number of answers per engine, and the rules for matching
  sentences are constants in `backend/engine/answers.py`. Changing any of them
  changes the facts a keyword gets, so it bumps the builder version.
- The overview wait adds the overview surcharge to the main keyword's search
  only, not to "also cover" or deeper searches.
