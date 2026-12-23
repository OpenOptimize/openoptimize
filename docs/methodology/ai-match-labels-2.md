# When does a draft cover a fact? Second version

The rule used to label the test set for automatic ticks (#206, [spike 4](ai-match-spike-4.md)). It is the
[first version](ai-match-labels.md) with the gaps that spike 3 found filled: either-or facts, limits, sums, and facts too
vague to check. Every labeller gets this page and nothing else about earlier labels or results.

The question for each fact is: **would someone who read only this draft come away knowing what the fact says?**

There are three labels. Use only what the draft says, not what you know.

## Covered

The draft says the fact's **main point**, and nothing that changes its meaning is left out or different.

1. **Wording is free.** Synonyms, other word order and a claim spread over several sentences all count.
2. **Every amount must agree.** The same amount, the same amount in other units, or ranges where one sits inside the
   other. Ranges that only partly overlap agree when the shared part is at least half of the shorter range. A limit ("up
   to", "at least", "or below") is a range too. A sum is the same amount when the draft gives the figure it is worked out
   from: "1.6 g per kg" covers "a 90 kg person needs 144 g".
3. **It must be about the same thing.** If the fact is about oil-based paint, the draft must be too. A draft that says it
   of all paint covers it; a draft that says it only of one brand or a narrower case does not.
4. **Reasons, examples and asides can be missing.** "Dry the pan completely to prevent rust" is covered by "dry the pan
   completely".
5. **A fact that lists things or steps** can miss **one** of them when it has three or more. With two, both are needed.
   The main action must be one of those present.
6. **A fact that offers a choice** ("use steel wool or sandpaper") is covered by **any one** of the choices. A list of
   things that all apply ("remove dead, damaged or diseased wood") is a list, not a choice: use 5.
7. **A condition that changes who or when it applies must be there.** "Descale monthly in hard water areas" is not
   covered by "descale every few months".

## Contradicted

The draft takes the other side **on the same point, for the same case**:

- an amount for the same thing with no overlap at all ("leave for 10 minutes" against "at least an hour");
- the opposite advice or claim ("a little soap is fine" against "never use soap");
- the draft mentions the claim only to call it wrong.

If the draft also says the fact plainly for the same case, use what it ends up advising. A different method, or an amount
for a different case, is not a contradiction.

## Missing

Everything else, including: the topic is mentioned but the point is not made; two or more parts are missing; ranges that
touch or overlap by less than half; you would have to guess.

## Worked examples

| Fact | Draft says | Label | Why |
| --- | --- | --- | --- |
| Wear rubber gloves, eye protection and a P2 mask. | "Put on a mask and gloves first." | covered | Three items, one missing (5). |
| Wear rubber gloves, eye protection and a P2 mask. | "Put on gloves first." | missing | Two items missing (5). |
| Rinse and dry immediately with a towel. | "Rinse it under hot water." | missing | Two parts, one missing (5). |
| Scrub with steel wool or sandpaper. | "Go over it with steel wool." | covered | One of the choices (6). |
| Keep it in an airtight container or wrap it tightly in foil. | "Store it in a sealed tub." | covered | One of the choices (6). |
| Dry the pan completely to prevent rust. | "Make sure the pan is bone dry before you put it away." | covered | The reason can be missing (4). |
| Oil-based paint, touch dry: 6–8 hours. | "Oil-based paint takes 6 to 10 hours to dry to the touch." | covered | One range sits inside the other (2). |
| Oil-based paint, touch dry: 6–8 hours. | "Oil-based paint is touch dry in an hour or two." | contradicted | Same paint, no overlap. |
| Oil-based paint, touch dry: 6–8 hours. | "Our water-based range is touch dry in an hour." | missing | A different paint. |
| Let the vinegar sit for at least an hour. | "Leave the solution for 30 minutes." | contradicted | Same step, no overlap. |
| Let the vinegar sit for 30–60 minutes. | "Leave it for an hour or two." | missing | The ranges only touch (2). |
| Avoid soap, as it strips the seasoning. | "It's a myth that you can't use soap." | contradicted | The opposite advice. |
| Pouring boiling water down the drain can dissolve grease. | "Flush with hot water to melt the grease." | missing | Boiling is the amount here, and hot is not boiling. |
| A higher score can improve your chances and may get you better rates. | "Lenders give their best rates to people with high scores." | missing | Two parts, one missing (5). |
| Descale monthly in hard water areas. | "If your water is hard, do this every month." | covered | Same amount, same condition. |

## Facts too vague to check

Before labelling, each fact is read on its own, without any draft. **It is too vague to check when two people could read a
draft and fairly disagree on whether it says this, because the fact itself does not say enough.** That is:

- it makes no claim about the subject ("Remember, individual experiences may vary", "Always trust your senses");
- it does not say what it is about, so it could belong to anything ("Remove and scrub with a wire brush" is clear;
  "Prune these roses straight after they flower" is not, as "these" is not in the fact);
- it is a heading, a label or a fragment with nothing said about it.

A broad fact that still says something definite ("The cost depends on the size of the system and the roof") is kept.
Codex and Claude each judge every fact without seeing the other's answer. A fact is dropped when both call it too vague.
