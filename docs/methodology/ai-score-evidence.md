# AI search score: the evidence for each check

Written 26 December 2026 for #208. The design is in [decision 0074](../decisions/0074-ai-search-score.md), and our own test is in
[trial 2](ai-score-simple-core.md). Sources were read in December 2026.

## Summary

The AI score has three parts: **Coverage (70 points)**, **Answer up front (20)** and **Clear and quotable (10)**. Every check that earns points can be traced to at least one named source: Microsoft's published guide, a Google patent, or the documentation of the systems that split pages up for AI.

Three limits apply throughout:

- **No source proves that these checks get a page cited.** Microsoft says its advice improves "eligibility" and that "there's no secret sauce that guarantees selection in AI answers".
- **A patent shows a method Google designed.** It doesn't show that Google uses it today.
- **The 70/20/10 split is our judgement.** The sources support what to check, not how many points each check is worth.

## How AI search uses a page

1. **It splits the page into pieces.** Microsoft: assistants "break content down, a process called parsing, into smaller, structured pieces that can be evaluated for authority and relevance" [1].
2. **It picks the pieces that match the question.** Those pieces, not whole pages, "are what get ranked and assembled into answers" [1].
3. **It writes an answer and links to pages that back it up.** A Google patent describes checking each part of an AI answer against a page, and linking the page if it "verifies" that part [4].

So a page needs to say the right things (Coverage), say the main one early (Answer up front), and still make sense once it has been cut into pieces (Clear and quotable).

## The checks and what backs them

### Coverage: 70 points

*Does the draft state the facts AI answers keep giving for this keyword?*

- **Google patent, answer scoring** [3]. It builds a list of "likely answer terms" from the top-ranked pages. In one version, a term counts for more when more of those pages contain it. A passage scores higher when it contains those terms. Our check rests on a similar idea, but uses facts repeated across AI answers rather than words from ranking pages.
- **Google patent, AI summaries** [4]. A page is linked when its content verifies part of the answer. A page that never states the fact can't do that.
- **Our own trial.** Two independent AI judges, who didn't see the scores, said the draft improved at all 40 steps when it followed the score's tips.

**Strength: the best supported of the three parts.**

### Answer up front: 20 points

*Do roughly the first 100 words answer the question, with something specific, and without a warm-up?*

- **Google patent, answer scoring** [3]. On where a passage sits on the page: "The higher the location results in a higher score." It also marks a passage down if it lacks the type of thing the question asks for, such as a person for a "who" question.
- **Microsoft** [1]. "Concise answers: One- to two-sentence responses that directly address a question." It also says to "anchor claims in measurable facts".
- **Addy Osmani, a director at Google Cloud AI** [5]. "Front-load the useful stuff. The first 500 tokens of any page should answer: what is this, what can it do, and what do I need to get started."

**Strength: good support for the idea.** The 100-word window is our choice. It is stricter than Osmani's 500 tokens, which is roughly 330 words. In our trial, this part didn't put drafts in a better order than Coverage alone.

### Clear and quotable: 10 points, shared equally by three checks

**1. Headings say what the section covers**

- **Microsoft** [1]. Headings "act like chapter titles that define clear content slices". Its example replaces "Learn More" with "What Makes This Dishwasher Quieter Than Most Models?"
- **Google patent, headings** [2]. This patent is about headings. A passage can score higher when the heading above it closely matches the question. For "How far away is the moon", the heading "The Distance from the Earth to the Moon" gets the strongest boost.
- **Google Cloud** [6]. Its AI search product can attach a page's headings to each piece, which "can help prevent context loss in chunk retrieval and ranking". This setting is off by default.

**Strength: the best supported of these three checks.** The patent backs what our current rule does: look for the keyword's words in the heading. Microsoft's "Learn More" example backs a second step, spotting vague headings, which isn't built yet.

**2. Sections are 300 words or fewer**

- **Microsoft Azure** [7]. "We recommend starting with a chunk size of 512 tokens (approximately 2,000 characters)." That is about 330 English words, so a 300-word section usually fits in one piece.
- **Google Cloud** [6]. Pieces are 100 to 500 tokens, with a default of 500. All the text in a piece comes from the same part of the layout.
- **Anthropic** [8]. Pieces are "usually no more than a few hundred tokens".
- **Google patent, headings** [2]. A passage that captures only a small share of its section "may indicate the candidate answer passage is incomplete".
- **Microsoft** [1]. "Avoid long walls of text: They blur ideas together and make it harder for AI to separate content into usable chunks."

**Strength: good reasoning, not proof.** Sizes vary: the same Azure page gives 200 words as an example for fixed-size pieces, and another Google Cloud product suggests 1,024 tokens [12]. Our 300 words sits inside that range. These are settings for products businesses build with. Neither ChatGPT nor Google Search publishes its own. The 300 figure is our working from the sizes above.

**3. Sentences make sense on their own**

- **Microsoft** [1]. "Self-contained phrasing: Sentences that make sense even when pulled out of context."
- **Anthropic** [8]. It shows the problem with "The company's revenue grew by 3% over the previous quarter": alone, it doesn't say which company or when. Anthropic's fix is for the search system to add the missing context, not the writer.
- **Google patent, answer scoring** [3]. Passages that begin with words such as "however" or "conversely" score lower, as may those with partial sentences.
- **Our own test of 469 ranking pages.** This was the only one of five quotability rules linked to being cited, and only just.

**Strength: good.** One study found that replacing pronouns with names barely changed whether a passage was found, though it helped small models answer [9].

## Why there is no paragraph limit

**An earlier version also scored paragraphs of 60 words or fewer.** We found no source for that number, and it showed no link to citation in our own test. Very long paragraphs are now a tip, backed by Microsoft's "walls of text" advice.

We rescored the trial drafts without it. The scores put drafts in the same order as the judges just as often as with it (78%, the same as 80/20 with the opening checked by rule), and still rose at all 40 steps. This used drafts we had already seen, so it shows the change does no harm, not that it is better.

Pages cited by AI also did slightly better on the three checks together (74 out of 100, against 70 for uncited pages). Once page length is allowed for, that gap could be chance. We had already studied these pages.

## Tips that don't earn points

| Tip | Source | Why it is only a tip |
|---|---|---|
| Use lists, steps and tables where they suit | Microsoft [1]; the headings patent can boost list passages [2] | Microsoft also warns against overusing them |
| Swap vague claims ("cutting-edge") for facts | Microsoft [1] | Coverage already rewards the facts that matter |
| Split sentences that pack in several claims | Microsoft [1] | Hard to judge fairly by rule |
| Try a question as a heading | Microsoft [1]; the headings patent can boost an answer that follows a question [2] | The Australian Government Style Manual advises against question headings [10] |
| Keep heading levels in order | Osmani [5] | His advice is for technical documentation |

## Where the sources disagree

**Google's public advice is different from Microsoft's.** Google says "You don't need to write in a specific way just for generative AI search" and "There's no requirement to break your content into tiny pieces" [11]. It does still recommend headings and clear sections for readers.

The app should therefore say **"Microsoft recommends"**, never "AI search engines recommend". It should describe this part as "easier to read and quote", never "more likely to be cited".

**Osmani is writing about something narrower.** His article covers coding agents reading technical documentation, and he says his audience is developers. His reasoning about agents skimming and cutting off long pages is useful, but it isn't evidence about Google Search or ChatGPT citations. His page limits (15,000 to 25,000 tokens) are far longer than a normal article, so they don't give us a length check.

## Sources

1. Microsoft Advertising, [Optimizing Your Content for Inclusion in AI Search Answers](https://about.ads.microsoft.com/en/blog/post/october-2025/optimizing-your-content-for-inclusion-in-ai-search-answers), October 2025
2. Google, [US 9,959,315: Context scoring adjustments for answer passages](https://patents.google.com/patent/US9959315B1/en), granted May 2018
3. Google, [US 9,940,367: Scoring candidate answer passages](https://patents.google.com/patent/US9940367B1/en), granted April 2018
4. Google, [US 11,769,017: Generative summaries for search results](https://patents.google.com/patent/US11769017B1/en), granted September 2023
5. Addy Osmani, [Agentic Engine Optimization](https://addyosmani.com/blog/agentic-engine-optimization/), 2026
6. Google Cloud, [Parse and chunk documents](https://docs.cloud.google.com/generative-ai-app-builder/docs/parse-chunk-documents)
7. Microsoft Azure, [Chunk large documents for vector search](https://learn.microsoft.com/en-us/azure/search/vector-search-how-to-chunk-documents)
8. Anthropic, [Contextual Retrieval](https://www.anthropic.com/engineering/contextual-retrieval)
9. [arXiv 2507.07847](https://arxiv.org/abs/2507.07847), on replacing pronouns before retrieval
10. Australian Government Style Manual, [Headings](https://www.stylemanual.gov.au/structuring-content/headings)
11. Google Search Central, [guide to generative AI search](https://developers.google.com/search/docs/fundamentals/ai-optimization-guide)
12. Google Cloud, [Use Document AI layout parser with Vertex AI RAG Engine](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/layout-parser-integration)
