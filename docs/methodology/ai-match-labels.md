# When does a draft cover a fact?

The rule used to label the test set for the AI fact matcher (#206). Written before any label in the third test set was
made, with examples from the first one. Every labeller gets this page and nothing else about earlier labels or results.

The question for each fact is: **would someone who read only this draft come away knowing what the fact says?**

There are three labels. Use only what the draft says, not what you know.

## Covered

The draft says the fact's **main point**, and nothing that changes its meaning is left out or different.

1. **Wording is free.** Synonyms, other word order and a claim spread over several sentences all count.
2. **Every amount must agree.** The same amount, the same amount in other units, or ranges where one sits inside the
   other. Ranges that only partly overlap agree when the shared part is at least half of the shorter range.
3. **It must be about the same thing.** If the fact is about oil-based paint, the draft must be too. A draft that says it
   of all paint covers it; a draft that says it only of one brand or a narrower case does not.
4. **Reasons, examples and asides can be missing.** "Dry the pan completely to prevent rust" is covered by "dry the pan
   completely".
5. **A fact that lists things or steps** can miss **one** of them when it has three or more. With two, both are needed.
   The main action must be one of those present.
6. **A condition that changes who or when it applies must be there.** "Descale monthly in hard water areas" is not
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
| Place a bucket under the trap, unscrew it, clear it, rinse it and refit it. | "Put a bucket under the sink, undo the trap, clean it out and screw it back." | covered | Five steps, only the rinse is missing (5). |
| Dry the pan completely to prevent rust. | "Make sure the pan is bone dry before you put it away." | covered | The reason can be missing (4). |
| Oil-based paint, touch dry: 6–8 hours. | "Oil-based paint takes 6 to 10 hours to dry to the touch." | covered | One range sits inside the other (2). |
| Oil-based paint, touch dry: 6–8 hours. | "Most paint is touch dry in an hour or two." | contradicted | Said of all paint, so of oil-based paint too, with no overlap. |
| Oil-based paint, touch dry: 6–8 hours. | "Our water-based range is touch dry in an hour." | missing | A different paint. |
| Let the vinegar sit for at least an hour. | "Leave the solution for 30 minutes." | contradicted | Same step, no overlap. |
| Let the vinegar sit for 30–60 minutes. | "Leave it for an hour or two." | missing | The ranges only touch (2). |
| Avoid soap, as it strips the seasoning. | "It's a myth that you can't use soap." | contradicted | The opposite advice. |
| Pouring boiling water down the drain can dissolve grease. | "Flush with hot water to melt the grease." | missing | Boiling is the amount here, and hot is not boiling. |
| A higher score can improve your chances and may get you better rates. | "Lenders give their best rates to people with high scores." | missing | Two parts, one missing (5). |
| Descale monthly in hard water areas. | "If your water is hard, do this every month." | covered | Same amount, same condition. |

## How it is used

Two labellers from different model families label every case with this page alone. Neither sees the other's labels, the
earlier labels or any method's results. Where they agree, that is the label. Where they differ, the case is settled by this
rule, and the settled label is recorded beside both of theirs.
