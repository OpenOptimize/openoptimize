# What content scoring tools say about how they work

A survey of what commercial content tools say publicly about how they pick terms and score drafts, researched on 12 December 2026 from vendor documentation and blogs. It is here so contributors can see what the field does before changing what OpenOptimize does. See the [method](README.md) for how OpenOptimize uses it.

Labels: **[V]** vendor docs or blog, **[3P]** third party, **[inf]** our inference. "ND" means not disclosed in the sources we could reach. No vendor publishes a full formula except MarketMuse (nearly complete) and Rankability (top-level weights). Vendors change their products and their docs; treat this as a snapshot, and correct it by pull request.

Source access caveats: Frase's legacy help centre (help.frase.io) now redirects to new docs that no longer describe Topic Score; some MarketMuse help pages returned 404 / certificate errors on fetch, so those rows rely on search-index snippets of the vendor pages (marked *snippet*). The Search Engine Land article returned 403 (snippet only). The Originality.ai study URL now serves a product page.

---

## 1. Surfer (Content Editor / Content Score)

| Item | What is public |
|---|---|
| Competitors | Top 10 organic results for keyword + location are listed (load 10 more on demand); default selection is the 5 of the top 10 with the highest Content Score. Minimum 3 distinct domains or the score can be 0. Users told to drop intent mismatches, authority-only rankers and word-count outliers. A separate doc says the Editor benchmarks against the "top 20 pages" (inconsistent across docs). [V] |
| Term extraction | Terms ranked by "prominence" in competitor content and relevance to the topic; NLP entities/sentiment via Google's NLP API or Surfer's own NLP engine depending on language. N-gram method ND. [V] |
| Term weight | Sorted by relevance; high-impact terms that appear consistently across top pages are prioritised. Formula ND. [V] |
| Usage ranges | Audit docs: lower bound = average of selected competitors, upper bound = the highest-using competitor; density is rescaled to your current word count. "True Density" is named but never defined. Hyperlinked (anchor) text is excluded from counts. [V] |
| Headings | Terms can be flagged as heading terms; exact keyword in H1 and keywords above the fold matter. [V] |
| Score composition | 0-100, combining an SEO Score and an AI Search Score (Facts Coverage + Upfront Intent Alignment). Weights ND. Term use is stated to weigh more than structure. Max achievable score changes when competitors/terms/structure are customised. [V] |
| Overuse | Docs warn against over-optimising a single term and say mechanically "turning boxes green" can lower the score; penalty mechanics ND. [V] |
| Words/images/headings | Word count, heading count, paragraphs and images (with alt text) contribute, but are "not the primary drivers". [V] |
| Targets | <33 poor, 33-66 partial, >66 ready; aim 10-20 points above competitors, not 100. [V] |

Sources: https://docs.surferseo.com/en/articles/5700317-what-is-content-score · https://docs.surferseo.com/en/articles/5700365-content-score-in-the-editor-explained · https://docs.surferseo.com/en/articles/6109757-answering-your-most-frequent-content-score-questions · https://docs.surferseo.com/en/articles/5700359-how-to-use-the-customization-panel-in-content-editor · https://docs.surferseo.com/en/articles/7434130-audit-glossary

## 2. NeuronWriter

| Item | What is public |
|---|---|
| Competitors | Top 30 ranking pages form the corpus (vendor says this dampens outliers); user picks competitors from the SERP. [V] |
| Term extraction | Vendor blog describes TF-IDF over the competitor corpus plus BM25-style length normalisation and saturation, then an ML "reranking" step (co-occurrence, intent). N-gram details and any external NLP API ND. [V] |
| Term weight | TF-IDF/BM25 score; surfaced as must-have vs recommended tiers. Basic vs extended term sets are visible in the UI but their relative weights are ND (third-party guides describe both as tracked used/target). [V]/[3P] |
| Usage ranges | Per-term recommended range "based on top-ranking competitors", scaled by document length; exact rule ND. [V] |
| Headings | Separate checks for partial query match in meta title, description, H1 and H2; score rises with terms in text *and* headings. [V] |
| Score composition | 0-100; checklist = query matches in title/description/H1/H2, suggested-term usage, text length, over-optimisation. Weights ND. [V] |
| Overuse | Red state for overused terms; an over-optimisation detector based on a BM25 saturation curve. [V] |
| Words | Target length = average of top pages adjusted for topic; length is a checklist item. Images ND. [V] |

Sources: https://neuronwriter.com/faqs/what-is-content-score-and-what-the-main-text-parameters-are-displayed-in-the-editor/ · https://neuronwriter.com/how-neuronwriter-uses-tf-idf-bm25-to-measure-true-content-relevance/ · https://neuronwriter.com/faqs/what-are-nlp-terms-in-neuronwriter-and-how-to-apply-them/ · [3P] https://marcandrews.com/neuronwriter-content-score-explained-improve-your-seo/

## 3. Frase

| Item | What is public |
|---|---|
| Competitors | Legacy docs: top 20 Google results for the query (*snippet*); user can deselect sources. Frase's own 2026 blog describes the classic model as analysing the top 20-30 results. [V] |
| Term extraction | "Topics" = phrases the top pages use; method ND. Current docs: keywords only count on whole-word matches. [V] |
| Usage targets | Legacy: each topic shows your count vs the **average** count across sources (e.g. 0/1 → 1/1) (*snippet*). [V] |
| Score composition | Legacy Topic Score: percentage reflecting topic coverage vs those averages; formula ND. Current product: separate 0-100 SEO, GEO and E-E-A-T scores; SEO covers keyword placement (esp. headings), heading hierarchy, section depth, links. Weights ND. [V] |
| Benchmark | Average competitor score = mean score of the SERP sources; guidance was to beat it (one page said by ~30%). Current docs: 70-85+ is solid. (*snippet* / [V]) |
| Overuse | ND. |

Sources: https://docs.frase.io/feature-reference/content-scores-explained · https://docs.frase.io/using-frase/understand-content-scores · https://frase.io/blog/content-optimization-is-dead · legacy (now redirecting): https://help.frase.io/article/343-frase-topic-score-for-on-page-optimization · https://help.frase.io/article/439-competitor-serp-scores

## 4. Clearscope

| Item | What is public |
|---|---|
| Competitors | Top 30 results per IBM's case study [3P, vendor-partner]; current support docs just say "top-ranking results". |
| Term extraction | Originally IBM Watson Natural Language Understanding: strip boilerplate, extract concepts, score by salience (IBM case study). 2023 vendor blog: built on Google Cloud Natural Language, IBM Watson and OpenAI models with its own layer on top. [V]/[3P] |
| Term weight | Importance 1-10 per term, based on how much it appears in competitor articles. [V] |
| Usage ranges | "Typical uses" range per term, explicitly a guide not a rule. Derivation (percentile etc.) ND. [V] |
| Headings | Heading-specific term suggestions exist in the UI; scoring effect ND. Outline tab shows heading structures of top 30 pages. [V] |
| Score composition | Letter grade F to A++; rises as more recommended (and more important) terms are included. Formula ND. [V] |
| Overuse | Not described; grade is driven by inclusion, so repetition beyond first use appears not to matter [inf]. |
| Words/readability | Typical word count = **median** of page-one results (usually top 10); readability shown separately. Neither stated to affect grade. [V] |

Sources: https://www.clearscope.io/support/how-does-clearscope-grade-your-content · https://www.clearscope.io/support/how-does-the-typical-word-count-get-calculated · https://www.clearscope.io/blog/what-is-clearscope · https://www.ibm.com/case-studies/clearscope

## 5. MarketMuse

| Item | What is public |
|---|---|
| Corpus | Topic model built from hundreds to thousands of documents on the subject, not only the SERP; the top 20 SERP results are used separately to set target/average score and word count (*snippet*). [V] |
| Terms | Model returns 50 related topics ranked by relevance. Algorithm ND (proprietary topic modelling). [V] |
| Usage ranges | "Suggested mentions" bands: 0, 1-2, 3-10, 10+ (colour-coded); vendor says this is not keyword density (*snippet*). [V] |
| Score composition | **Disclosed**: 1 point per mention of a topic, capped at 2 per topic; 50 topics x 2 = 100 (*snippet*). [V] |
| Overuse | Capped at 2 mentions per topic, so repetition earns nothing. [V] |
| Targets | Target Score = recommended minimum derived from top-20 competitors; Average Score also shown; target word count with roughly ±10% guidance. Word count is not in the score. [V] |

Sources: https://help.marketmuse.com/support/solutions/articles/80001167786-what-is-content-score- · https://docs.marketmuse.com/marketmuse-terminology/what-is-content-score/ · https://help.marketmuse.com/support/solutions/articles/80001167844-suggested-mentions · https://help.marketmuse.com/support/solutions/articles/80001167836-what-do-the-colors-mean- · https://docs.marketmuse.com/workflows/optimize/

## 6. Page Optimizer Pro (POP)

| Item | What is public |
|---|---|
| Competitors | Recommended: all page-one sites, including those below you; exclude social sites (Facebook, YouTube, Pinterest). Algorithm is said to discount outliers. [V] |
| Terms | Keyword, variations and contextual terms counted per page section; optional Google NLP API entities/categories dashboard (shared vs missing entities). [V] |
| Usage ranges | "Important Terms Range" per section; derivation ND. [V] |
| Score composition | Percentage. In brief mode, a section earns full credit once its important-term count is inside the range; closer to range = higher. Section weights ND. Signals mode scores against competitor comparison data. [V] |
| Overuse | Being in range can still hide over-optimised individual terms; an optional re-score includes over-optimised terms. [V] |
| Targets | ~80% typically enough; 100% not always advisable because competitors make mistakes. [V] |

Sources: https://www.pageoptimizer.pro/help/what-is-a-good-score-in-pop · https://www.pageoptimizer.pro/help/understanding-and-managing-over-optimization-in-pop-after-recent-updates · https://www.pageoptimizer.pro/help/who-should-i-pick-as-a-competitor · https://www.pageoptimizer.pro/help/pop-google-entities-dashboard

## 7. Semrush SEO Writing Assistant / SEO Content Template

| Item | What is public |
|---|---|
| Competitors | Top 10 Google results ("rivals") for keyword, location and device. [V] |
| Terms | "Semantically related" keywords common in top-ranking content; method ND. [V] |
| Score composition | Overall score out of 10 across four pillars: Readability, SEO, Originality, Tone of Voice. Weights ND. [V] |
| Readability/length | Flesch reading ease; target = benchmark from top-10 rivals; recommended word count from rivals (rule ND). Both user-adjustable, and adjusting changes the score. [V] |
| Overuse | Keyword-stuffing warning when a keyword is too frequent; threshold ND. [V] |
| Other checks | Keyword in title, image alt attributes, broken/excess links. Headings not mentioned. [V] |

Sources: https://www.semrush.com/kb/814-seo-writing-assistant · https://www.semrush.com/kb/591-where-do-the-seo-content-template-recommendations-come-from · https://www.semrush.com/features/seo-content-template

## 8. Ahrefs AI Content Helper

| Item | What is public |
|---|---|
| Competitors | Top-ranking pages, grouped by detected search intent; user picks the intent or specific pages. Count ND. [V] |
| Unit of scoring | AI-identified **topics**, not terms. Each topic gets a 0-100 coverage score for your draft and for each competitor. [V] |
| Score composition | 0-100; 100 = full coverage of all topics found in top pages. How coverage is measured (embeddings, LLM judgement) ND; We found no vendor confirmation of cosine similarity. [V] |
| Overuse | Vendor states term variants and keyword stuffing do not raise the score. [V] |
| Not scored | Title tag and meta description; adding keywords to headers said not to help. Word count shown only as competitor context. [V] |

Sources: https://help.ahrefs.com/en/articles/9879434-about-the-new-ai-content-helper · https://ahrefs.com/blog/ai-content-helper/ · https://ahrefs.com/blog/ai-content-optimization-tools/

## 9. Dashword

| Item | What is public |
|---|---|
| Competitors | Top 30 Google results for keyword + country; each gets its own score and word count; top-3 and top-10 averages shown as benchmarks. [V] |
| Terms | Keywords detected as important/relevant, each with an importance score, sorted descending. Method ND. [V] |
| Score | Letter grade (F- to A+ per third-party reviews); muted terms are removed from the score and feed back into extraction. Formula, overuse handling ND. [V]/[3P] |
| Words | Recommended length from competitors. [V] |

Sources: https://dashword.com/how-to-use · [3P] https://www.techradar.com/pro/dashword-review

## 10. Rankability

| Item | What is public |
|---|---|
| Score composition | **Disclosed**: 0-100 = 85% concept coverage + 15% primary-keyword placement (title tag, H1, first 100 words, meta description, early H2/H3). [V] |
| Term weight | Core concepts weigh more than supporting ones; aliases map to the same concept. [V] |
| Overuse | Repeating a covered concept earns nothing; above-range usage shows yellow. [V] |
| Brand noise | Saved competitor names are excluded on ordinary pages (kept for comparison formats); "reference-only" and unverified suggestions are shown but not scored. [V] |
| Words/headings | Word-count range is context only; headings matter only via the placement check. Competitor count and extraction method ND. Target 70+. [V] |

Source: https://help.rankability.com/copywriter/understanding-your-content-score

## Others (brief)
- **NeuralText**: score reflects coverage of topics found in the SERP [V] https://docs.neuraltext.com/feature-guides/content-optimization/content-score
- **Originality.ai Content Optimizer** (retired): matched keyword density to within 0.25% of up to 10 competitor URLs [V] https://originality.ai/blog/predictive-seo-content-optimization-accuracy

---

## Independent evidence

| Study | Sample | Finding | Caveats |
|---|---|---|---|
| Ahrefs (updated May 2025) | 20 random keywords; Surfer, Frase, NeuronWriter, Clearscope, AI Content Helper | "Weak correlations everywhere"; NeuronWriter and Ahrefs' own tool best. Per-tool figures are only in a chart; secondary sources report roughly 0.10-0.32. Spearman and Kendall averaged, computed per keyword. | Vendor study; tiny sample; forum/video results excluded; Clearscope grades converted to numbers by ChatGPT. |
| Surfer (2025) | 10,000 queries, top 100 each, ~1M SERP rows | Spearman 0.28 between Content Score and position; ~0.30 for "consequence" queries down to ~0.19 for short-fact/how-to. | Vendor study, methodology not published, SEO side only. |
| Originality.ai (2025) | ~100 keywords [3P] | Reported as Surfer 26% vs Clearscope 17.5% [3P via Clearscope]. | Original page no longer hosts the study; figures unverified. |

- Clearscope's rebuttal: correlations this low do not meaningfully predict rankings, and Surfer's figure lacks a linked method. [V]
- Search Engine Land (snippet): every study was run by a vendor whose own tool came out best, and none controlled for links or authority; scores help with the retrieval "first gate", not final ranking. [3P]

Sources: https://ahrefs.com/blog/seo-content-score-study/ · https://surfer.ai/blog/surfer-content-score-study · https://www.clearscope.io/blog/clearscope-vs-surferseo · https://searchengineland.com/content-scoring-tools-work-but-only-for-the-first-gate-in-googles-pipeline-469871

## Common patterns across the field

1. **Corpus = the SERP.** Top 10 (Semrush, Surfer list, POP page one), top 20 (Frase, MarketMuse targets), or top 30 (NeuronWriter, Clearscope, Dashword). Only MarketMuse claims a wider corpus for the term model.
2. **Curate before computing.** Surfer auto-selects the 5 best-scoring of the top 10 and requires 3 distinct domains; POP drops social sites; every tool lets users deselect outliers. Competitor choice changes the maximum score.
3. **Importance = cross-document prevalence.** Clearscope 1-10, NeuronWriter TF-IDF/BM25, Surfer "prominence", Dashword importance grade. Entity APIs (Google NLP, Watson) are a supplement, not the core.
4. **Ranges come from competitor average to competitor maximum**, rescaled to draft length (Surfer explicit; NeuronWriter similar). Frase used the plain average; Clearscope a "typical" range; MarketMuse fixed bands.
5. **Two score families.** (a) Range-matching/density scores (Surfer, NeuronWriter, POP, Frase legacy). (b) Capped-coverage scores where presence matters and repetition earns nothing (MarketMuse 2-point cap, Rankability, Clearscope [inf], Ahrefs topics).
6. **Placement is a small separate component**: title, H1, early H2, first 100 words (Rankability 15%; NeuronWriter and Surfer check similar slots).
7. **Word count, images, heading counts are benchmarks**, usually a minor or zero score input (median or mean of page one).
8. **Targets are relative**: beat the competitor average by a margin (Surfer +10-20, Frase ~+30%, MarketMuse Target Score), not 100. Typical "good" threshold 67-80.
9. **Formulas are secret.** Only MarketMuse and Rankability publish arithmetic.
10. **2025-26 shift**: a second "AI search/GEO" score alongside the SEO score (Surfer, Frase, Clearscope AI term presence) and topic-level LLM scoring (Ahrefs).

## Known failure modes

- **Pasteable scores / stuffing.** Ahrefs reports that in some tools pasting the term list alone yields a near-perfect score. Coverage caps and overuse flags are the vendor responses. https://ahrefs.com/blog/seo-content-score-study/
- **Over-optimisation hidden by "in range".** POP concedes a 100% page can still be over-optimised on specific terms; Surfer says chasing 100 can hurt. (sources above)
- **Homogenised content.** Frase's own post-mortem: matching the SERP average made pages converge on the same terms and structure. https://frase.io/blog/content-optimization-is-dead
- **Outliers and intent mismatch skew targets.** One 9,000-word page among 1,000-word pages produces unrealistic guidance (Surfer); branded queries cluster on few domains and can zero the score. (Surfer docs above)
- **Term noise and brand names.** Tools ship blacklists/mute buttons (Surfer, Dashword) and Rankability explicitly filters competitor names, which implies raw extraction regularly surfaces them [inf]. We found no vendor quantifying the noise rate.
- **Boilerplate contamination.** Surfer excludes anchor text and warns that nav/footer text changes scores between its own tools; Watson-era Clearscope stripped sidebars/footers.
- **Copying competitors' mistakes.** POP warns 100% may mean replicating competitor errors.
- **Weak, confounded evidence.** Best published correlation is ~0.3, all from vendors, with no control for links/authority.
- **Blind spots.** Rankability states the score says nothing about accuracy, originality or future rankings.
