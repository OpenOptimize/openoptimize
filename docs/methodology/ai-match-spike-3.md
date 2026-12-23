# Spike 3: a test set that can be trusted, and the matchers run again

Refs [#206](https://github.com/OpenOptimize/openoptimize/issues/206). Follows [spike 2](ai-match-spike-2.md), which found
no method good enough and blamed part of that on the test set. Code and data are in `packages/ai-match-spike/`.

## The pass mark, set before testing

This section was written and committed before any label was made or any method was run. The numbers are spike 2's,
unchanged.

A method passes only if all of these hold:

1. **"This draft covers this fact": at least 90% precision and at least 80% recall.**
2. **Contradictions: at least 80% precision, or no contradiction flags at all.**
3. In **each** of four groups: the tuning keywords, all drafts; the tuning keywords, published pages only; the held-out
   keywords, all drafts; the held-out keywords, published pages only.

Contradicted and missing both count as "not covered" for the first point.

The held-out keywords are used once. Settings are chosen on the tuning keywords only, by the same measure as spike 2
(F0.5 for "covered": precision counts twice as much as recall), and frozen before the held-out keywords are scored. If a
bug forces a second run on them, this page will say so.

A pass on the point estimate is what the bar asks for. The counts and a 95% range are given beside each percentage, so a
narrow pass can be seen for what it is.

## The test set

- **Tuning keywords:** the ten from #230, with the same 20 published page addresses and ten planted drafts. Their facts are
  sampled again and read by the builder from #322 (0.10.0). The old check half is part of this set now: it has been looked
  at twice.
- **Held-out keywords:** seven new ones, chosen before anything was fetched because sources tend to disagree on them:
  how often should you replace a mattress; how long does cooked chicken last in the fridge; how much protein do i need to
  build muscle; how to remove rust from tools; when to prune roses in australia; how much does it cost to install solar
  panels in australia; how often should you service your car. Each has its first three readable organic results (not video
  or social sites, 200 to 3,500 words, by rank) and one planted draft.
- **Facts per keyword:** at most 16. All of them when there are 16 or fewer; otherwise the 8 most backed, and 8 spaced
  evenly through the rest, so less agreed facts are tested too.
- **Labels:** by [the written rule](ai-match-labels.md).
- **Differences:** settled by the rule, with the reason recorded beside each. They are close calls, so the results are
  also given for only the cases where both labellers agreed from the start. The pass mark is judged on the full set.

## Result: nothing passes

**No method cleared the pass mark.** Only the paid language model came near it, and it is not allowed to set a number. The
held-out keywords were scored once. No second run was needed.

- **The best method that is not a language model is right when it speaks, but misses most of what is there.** The trained
  mix of every score is right 92% of the time on the held-out drafts and finds 36% of the covered facts. The mark is 80%.
- **The language-model judge also fails.** Claude Sonnet finds 95% of the covered facts, but is right 88% of the time,
  under the 90% mark. This is a narrow miss (see [either-or facts](#how-far-the-labels-can-be-trusted)). It passed on the tuning keywords (92%) and did
  not hold on new ones.
- **The largest open model we could run here fails by more.** Qwen 3.5 27B is right 80% of the time and finds 81%.
- **No contradiction flag can be trusted without a language model.** The setting that was right 9 times in 10 on the tuning
  drafts was right 3 times in 14 on the held-out ones.

Precision / recall for "covered". The mark is 90% / 80% in all four columns.

| method | tuning, all | tuning, pages | held-out, all | held-out, pages |
|---|---|---|---|---|
| 1. Spike 1 rule | 79% / 65% | 81% / 64% | 74% / 47% | 79% / 46% |
| 2. Words | 68% / 42% | 77% / 45% | 76% / 27% | 75% / 31% |
| 3. Words, amounts and opposites | 74% / 56% | 79% / 59% | 79% / 38% | 81% / 41% |
| 4. Embedding similarity | 78% / 45% | 84% / 49% | 69% / 46% | 74% / 48% |
| 5. Words or base entailment | 84% / 59% | 85% / 57% | 77% / 38% | 81% / 37% |
| 6. Words or large entailment | 92% / 50% | 90% / 47% | 88% / 29% | 86% / 27% |
| 7. Language-model judge (Claude Sonnet, advice only) | 92% / 98% | 94% / 97% | 88% / 95% | 88% / 96% |
| 7b. The same, against the Codex labels alone | 80% / 95% | 80% / 95% | 76% / 93% | 74% / 94% |
| 8. Words or large zero-shot entailment | 84% / 66% | 86% / 64% | 82% / 52% | 85% / 51% |
| 9. Reranker (bge-reranker-v2-m3) | 72% / 66% | 76% / 70% | 72% / 61% | 75% / 62% |
| 10. Fact checker (MiniCheck RoBERTa) | 92% / 55% | 94% / 54% | 88% / 29% | 87% / 29% |
| 11. Fact checker (MiniCheck DeBERTa) | 82% / 58% | 83% / 58% | 83% / 34% | 81% / 34% |
| 12. Fact checker (MiniCheck Flan-T5) | 80% / 66% | 81% / 66% | 82% / 48% | 82% / 48% |
| 13. Vote of four checkers | 88% / 56% | 91% / 53% | 86% / 27% | 89% / 26% |
| 14. Trained mix of every score | 93% / 56% | 93% / 55% | 92% / 36% | 92% / 38% |
| 15. Open language model on this server (Qwen 3.5 9B) | 77% / 82% | 77% / 82% | 79% / 74% | 83% / 77% |
| 16. Open language model on this server (Qwen 3.5 27B) | 86% / 88% | 86% / 90% | 80% / 81% | 80% / 83% |

Of the settings tried for the methods that run without a language model, roughly 4,700, none cleared both tuning groups
either. So the frozen choices did not hide a setting that would have passed.

## How far the labels can be trusted

Both labellers read every draft without seeing the other's labels. One was Codex, the other Claude.

| group | cases | same label | kappa |
|---|---|---|---|
| tuning, pages | 312 | 90.1% | 0.82 |
| tuning, planted drafts | 156 | 92.3% | 0.88 |
| held-out, pages | 336 | 84.2% | 0.71 |
| held-out, planted drafts | 112 | 83.0% | 0.74 |

- **The two labellers would not pass against each other.** Take Codex's labels as the truth on the held-out drafts, and
  Claude's "covered" is right 83% of the time (181 of 219). Two careful readers with the same written rule still disagree
  on about one case in six. This is agreement between two
  readers, not a proven ceiling, but it shows how much of the question is a matter of judgement.
- **The differences were settled by the Claude session that ran this spike,** by the rule, before any held-out result was
  seen. On the held-out drafts it sided with the Claude labels 52 times and with the Codex labels 20 times. Codex then
  settled the same differences without seeing those answers, and agreed on 35 of 72 (14 of 43 on the tuning drafts).
  They are close calls, and a person could fairly settle many of them the other way.
- **The result does not depend on them.** With Codex's settling instead, the judge falls to 81% / 93% and the trained mix
  to 90% / 37%. On only the cases both labellers agreed on from the start, the judge gets 89% / 100% and the trained mix
  94% / 40%. Nothing passes in any version.
- **The judge has a head start.** It is from the same family as one labeller and as the settler. Against the Codex labels
  alone it is right 76% of the time on the held-out drafts.
- **The rule did not say how to treat either-or facts,** such as "use steel wool or sandpaper". A draft with only one of
  them was labelled missing, as if both were needed. A review found this after the held-out check, so the labels were left
  as they were. Five of the judge's 30 wrong answers are of this kind. Counting all five as right would put it at 89.8% on
  all held-out drafts (221 of 246) and 89.4% on the pages (177 of 198): still under the mark, by a hair. Whether the judge
  is just over or just under 90% is more than this set can settle.
- **Contradictions on published pages** went from 6 in the old set to 34 in this one: 16 tuning and 18 held-out.

## Contradiction flags

Right / raised, with the number of real contradictions in the group in brackets: tuning, tuning pages, held-out, held-out
pages.

- 1. Spike 1 rule: 47/189 (67), 8/111 (16), 37/144 (63), 6/91 (18)
- Contradiction flags: 9/10 (67), 4/5 (16), 3/14 (63), 1/11 (18)
- 7. Language-model judge (Claude Sonnet, advice only): 59/64 (67), 16/18 (16), 56/58 (63), 14/14 (18)
- 7b. The same, against the Codex labels alone: 54/64 (60), 13/18 (14), 50/58 (58), 10/14 (17)
- 15. Open language model on this server (Qwen 3.5 9B): 6/7 (67), 0/1 (16), 15/20 (63), 2/7 (18)
- 16. Open language model on this server (Qwen 3.5 27B): 36/45 (67), 3/7 (16), 50/82 (63), 8/32 (18)

The Claude Sonnet judge is the only one to reach 80% in all four groups. Against the Codex labels alone it is right 10
times in 14 on the held-out pages, which is under the mark.

## What this means for a score

A score has to be right about the whole draft, so this is what each method's mistakes add up to on one of the 21 held-out
pages, which have 16 facts each.

| method | says covered, per page | wrong, per page | misses, per page | share of facts covered is off by, average (worst) |
|---|---|---|---|---|
| Trained mix | 3.5 | 0.3 | 5.4 | 32 points (56) |
| MiniCheck RoBERTa, one of the two most accurate single models | 2.9 | 0.4 | 6.1 | 36 points (63) |
| Large zero-shot entailment, the best balance without a language model | 5.2 | 0.8 | 4.2 | 22 points (44) |
| Qwen 3.5 27B | 9.0 | 1.8 | 1.4 | 11 points (25) |
| Claude Sonnet | 9.4 | 1.1 | 0.3 | 8 points (25) |

Without a language model, an automatic number would tell a writer that a good draft is a poor one. With one, the number
would come from a language model, which the project does not allow, and it would still be out by a quarter of the scale on
the worst page.

## Proposal: suggested ticks that the writer confirms

This is a proposal, not a decision. Nothing has been built.

The brief already lists the facts for the writer to tick ([decision 0049](../decisions/0049-fact-checklist.md)). That can
carry a score without an automatic matcher:

1. **A "Suggest ticks" button, used only when the writer asks.** A language model reads the draft and marks the facts it
   thinks are covered, each with the sentence it found.
2. **A suggestion counts for nothing until the writer confirms it.** It looks different from a tick, and saying no is one
   click. There is no "accept all" button, because that would let the model set the number.
3. **The score counts confirmed facts only,** and is worked out in TypeScript from the ticks. No model touches it. It
   stays apart from the SEO content score.
4. **If the draft changes after a tick,** the tick stays but is shown as worth another look when its sentence has gone.
5. **Without a language-model key there are no suggestions.** Ticking by hand still works, and so does the score.

**How often suggestions would be wrong.** On the held-out pages, Claude Sonnet made about nine suggestions a page, and one
of those was wrong. Seven of the 21 pages had none wrong. It missed one covered fact in about every three pages. By the
settled labels 12% of its suggestions were wrong; by the stricter Codex labels, 26%. The wrong ones were nearly all facts
the page leaves out or only half says: one of the 24 was a fact the page contradicts. A writer who confirmed everything without reading
would see a coverage figure about 8 points out on average, and 25 at worst.

**A free version is possible but thin.** The trained mix is wrong about once every three or four pages, but it suggests only
three or four facts of the nine that are there. It also needs all eight small models scored in this spike, which is too much to
ship. The two most accurate single models find
fewer. Large zero-shot entailment finds more, about four a page, and is wrong nearly once a page.

**What it would reverse.** Decision 0049 says the ticks are not a score and are never called one. Building this means the
maintainer changing that decision.

### Should structure count too?

#208 planned about 70% for facts covered, 15% for the answer up front and 15% for passages that are easy to quote. The last
two need to know *where* in the draft each fact is. A tick made by hand does not say: it holds only the fact's text. A
confirmed suggestion does, because it comes with a sentence. So the 70/15/15 split cannot be built on ticks alone. There
are three ways to go:

- **A. Facts only.** The score is the share of facts the writer has confirmed. The structure checks stay as advice beside
  it, as they are now. This is the simplest to explain, and every point is something the writer agreed to.
- **B. Facts plus the structure checks that exist.** The five checks in the
  [AI search advice](README.md#ai-search-advice) (answers first, sections, question headings, lists or tables, title and
  description) need no matcher and always give the same result. They look at the shape of the draft, not whether the
  opening holds the right facts. Nothing in this spike tests whether they matter to AI answers, so their weight would be a
  judgement. [Decision 0039](../decisions/0039-ai-search-readiness.md) gives them no number, so it would change too.
- **C. The #208 split,** with a sentence attached to every tick. The writer would have to pick a sentence for each fact
  ticked by hand.

The suggestion is A first, with B as a small, separate step if the maintainer wants structure in the number.

**Before building it:** test the exact model and prompt the app would use on this set. The judge here ran as Claude agents
in a coding session, not through the app, so its cost and time were not measured.

## What was not checked, and other limits

- **Some figures were worked out after the held-out check,** from the same saved answers: the per-page table, the results
  with the other model's settling, the either-or count and the three-passage version of row 1. No setting was changed.
- **Seven held-out keywords** are few. The ranges in the full table treat every case as separate, but cases on one keyword
  share their facts, so the ranges are only a guide to how a method would do on new keywords.
- **Row 1 is the first spike's rule, not the whole first spike.** It reads this study's passages (up to 16 a fact), where
  the first spike read only the three closest. Limited to the three closest, it gets 76% (90 of 119) / 40% (90 of 227) on
  the held-out drafts and 26 of 91 flags right. It fails either way.
- **Two of the 20 tuning pages had changed** slightly since the first spike (cast iron and drains, one sentence fewer each).
- **F0.5** is described above in the usual way, as counting precision twice as much as recall. In the formula itself,
  precision carries four times the weight.
- **One worked example in the labelling rule is arguable.** It treats "most paint is touch dry in an hour or two" as said of
  oil-based paint too. The page is kept as the labellers read it.
- **Memory, time and image size for the app were not measured,** because no method passed. The small models ran in Python
  with PyTorch, not in the Node runtime the app would use, so small score differences are possible. The Qwen models ran in
  Ollama.
- **Qwen 3.5 9B gave answers that could not be read** for 83 of 468 tuning cases and 89 of 448 held-out ones. They count
  as missing, so its recall is understated. Its precision fails either way.
- **Qwen 3.5 27B** is a 17 GB model. It took 3 to 4 seconds a fact on two 12 GB graphics cards.
- **Some facts are still too vague to check,** such as "Remember, individual experiences may vary" and "Always trust your
  senses". They are a fair share of the disagreements, and they would annoy a writer in any version of this.
- **One model was skipped:** Vectara's hallucination checker, because it runs its own code when it loads.
- **A sheet of 100 cases for a person to check** is made by `src/m3/sheet.ts`. It has not been filled in yet.

**Licences.** MIT: bge-small-en-v1.5, both large DeBERTa entailment models and the three MiniCheck models. Apache-2.0:
nli-deberta-v3-base, bge-reranker-v2-m3 and Qwen 3.5.

## Full table

Each cell is precision (right / said covered, 95% range) / recall (found / covered, 95% range).

| method | tuning, all | tuning, pages | held-out, all | held-out, pages | passes |
|---|---|---|---|---|---|
| 1. Spike 1 rule | 79% (115/146, 71%–85%) / 65% (115/177, 58%–72%) | 81% (88/108, 73%–88%) / 64% (88/138, 55%–71%) | 74% (107/144, 67%–81%) / 47% (107/227, 41%–54%) | 79% (84/107, 70%–85%) / 46% (84/181, 39%–54%) | no |
| 2. Words | 68% (75/110, 59%–76%) / 42% (75/177, 35%–50%) | 77% (62/81, 66%–84%) / 45% (62/138, 37%–53%) | 76% (62/82, 65%–84%) / 27% (62/227, 22%–33%) | 75% (57/76, 64%–83%) / 31% (57/181, 25%–39%) | no |
| 3. Words, amounts and opposites | 74% (100/136, 66%–80%) / 56% (100/177, 49%–64%) | 79% (82/104, 70%–86%) / 59% (82/138, 51%–67%) | 79% (86/109, 70%–86%) / 38% (86/227, 32%–44%) | 81% (74/91, 72%–88%) / 41% (74/181, 34%–48%) | no |
| 4. Embedding similarity | 78% (79/101, 69%–85%) / 45% (79/177, 38%–52%) | 84% (67/80, 74%–90%) / 49% (67/138, 40%–57%) | 69% (105/152, 61%–76%) / 46% (105/227, 40%–53%) | 74% (86/117, 65%–81%) / 48% (86/181, 40%–55%) | no |
| 5. Words or base entailment | 84% (104/124, 76%–89%) / 59% (104/177, 51%–66%) | 85% (79/93, 76%–91%) / 57% (79/138, 49%–65%) | 77% (86/112, 68%–84%) / 38% (86/227, 32%–44%) | 81% (67/83, 71%–88%) / 37% (67/181, 30%–44%) | no |
| 6. Words or large entailment | 92% (88/96, 84%–96%) / 50% (88/177, 42%–57%) | 90% (65/72, 81%–95%) / 47% (65/138, 39%–55%) | 88% (65/74, 78%–93%) / 29% (65/227, 23%–35%) | 86% (48/56, 74%–93%) / 27% (48/181, 21%–33%) | no |
| 7. Language-model judge (Claude Sonnet, advice only) | 92% (173/188, 87%–95%) / 98% (173/177, 94%–99%) | 94% (134/142, 89%–97%) / 97% (134/138, 93%–99%) | 88% (216/246, 83%–91%) / 95% (216/227, 92%–97%) | 88% (174/198, 83%–92%) / 96% (174/181, 92%–98%) | no |
| 7b. The same, against the Codex labels alone | 80% (150/188, 73%–85%) / 95% (150/158, 90%–97%) | 80% (114/142, 73%–86%) / 95% (114/120, 90%–98%) | 76% (188/246, 71%–81%) / 93% (188/202, 89%–96%) | 74% (147/198, 68%–80%) / 94% (147/157, 89%–97%) | no |
| 8. Words or large zero-shot entailment | 84% (116/138, 77%–89%) / 66% (116/177, 58%–72%) | 86% (88/102, 78%–92%) / 64% (88/138, 55%–71%) | 82% (119/145, 75%–87%) / 52% (119/227, 46%–59%) | 85% (93/110, 77%–90%) / 51% (93/181, 44%–59%) | no |
| 9. Reranker (bge-reranker-v2-m3) | 72% (116/162, 64%–78%) / 66% (116/177, 58%–72%) | 76% (96/126, 68%–83%) / 70% (96/138, 61%–77%) | 72% (139/193, 65%–78%) / 61% (139/227, 55%–67%) | 75% (113/151, 67%–81%) / 62% (113/181, 55%–69%) | no |
| 10. Fact checker (MiniCheck RoBERTa) | 92% (98/106, 86%–96%) / 55% (98/177, 48%–62%) | 94% (75/80, 86%–97%) / 54% (75/138, 46%–62%) | 88% (66/75, 79%–94%) / 29% (66/227, 24%–35%) | 87% (52/60, 76%–93%) / 29% (52/181, 23%–36%) | no |
| 11. Fact checker (MiniCheck DeBERTa) | 82% (102/125, 74%–87%) / 58% (102/177, 50%–65%) | 83% (80/96, 75%–89%) / 58% (80/138, 50%–66%) | 83% (78/94, 74%–89%) / 34% (78/227, 28%–41%) | 81% (61/75, 71%–89%) / 34% (61/181, 27%–41%) | no |
| 12. Fact checker (MiniCheck Flan-T5) | 80% (117/146, 73%–86%) / 66% (117/177, 59%–73%) | 81% (91/113, 72%–87%) / 66% (91/138, 58%–73%) | 82% (109/133, 75%–88%) / 48% (109/227, 42%–54%) | 82% (86/105, 73%–88%) / 48% (86/181, 40%–55%) | no |
| 13. Vote of four checkers | 88% (99/113, 80%–92%) / 56% (99/177, 49%–63%) | 91% (73/80, 83%–96%) / 53% (73/138, 45%–61%) | 86% (62/72, 76%–92%) / 27% (62/227, 22%–33%) | 89% (47/53, 77%–95%) / 26% (47/181, 20%–33%) | no |
| 14. Trained mix of every score | 93% (99/106, 87%–97%) / 56% (99/177, 49%–63%) | 93% (76/82, 85%–97%) / 55% (76/138, 47%–63%) | 92% (81/88, 84%–96%) / 36% (81/227, 30%–42%) | 92% (68/74, 83%–96%) / 38% (68/181, 31%–45%) | no |
| 15. Open language model on this server (Qwen 3.5 9B) | 77% (145/189, 70%–82%) / 82% (145/177, 76%–87%) | 77% (113/147, 69%–83%) / 82% (113/138, 75%–87%) | 79% (169/214, 73%–84%) / 74% (169/227, 68%–80%) | 83% (140/169, 76%–88%) / 77% (140/181, 71%–83%) | no |
| 16. Open language model on this server (Qwen 3.5 27B) | 86% (156/182, 80%–90%) / 88% (156/177, 83%–92%) | 86% (124/145, 79%–90%) / 90% (124/138, 84%–94%) | 80% (185/232, 74%–84%) / 81% (185/227, 76%–86%) | 80% (151/189, 74%–85%) / 83% (151/181, 77%–88%) | no |
