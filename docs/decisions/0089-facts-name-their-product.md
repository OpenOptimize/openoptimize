# 0089: Facts from AI answers name the product they are about

**Status:** accepted (2026-12-27). Issue #418. Amends [0067](0067-facts-that-stand-alone.md): which lines are given
their heading, and how two of them are matched.

## Context

For a keyword such as "best solar security camera", AI answers are a list of products with a few remarks under each.
Decision 0067 gave a line its heading only when it was an amount or had a label used twice. "Excellent for driveways and
backyards" was kept as written, so a writer could not tell which camera it meant. Answers that said it of different
cameras also backed each other, which made a fact no answer had given. Facts are 70 of the AI search score's 100 points.

## Decision

- **A remark is given the thing in the heading above it.** A remark opens with how good or suitable something is, or
  with an amount and no verb, or has a label that only makes sense under a name ("Best for", "Why choose it",
  "Drawback"). One that already opens with the thing's name is left alone.
- **An award is not part of the name.** "Best overall: Acme Two (or Acme Three)" and "Acme Two — best overall" are both
  the Acme Two. So is "Acme Two – $399". A price as a heading straight under the name does not close it; one further
  down opens a price band, which names nothing.
- **A side of the thing keeps the thing.** "Battery life" under "Acme Two" gives "Acme Two, battery life: ...".
- **No name, no fact.** Under "My top picks", or under no heading, a remark is dropped. A labelled line
  that says something whole ("Typical price: $80 to $120 per metre", "Why it matters: Primer helps paint stick") stays.
  When two or more labels come round again under one heading, they are the details of things no heading named, and go.
- **Remarks match only on the same thing.** Every word of one name must be in the other: "S340" and "S340 Pro" can match,
  "S340" and "E340" cannot. The name is then set aside, so two remarks are not alike for naming one product.
- **Praise never backs a complaint.** "Strong night vision" and "poor night vision", or the same words under "Pros"
  and "Cons", are two different things to say.
- **Two remarks on one thing that share 60% of their words are one fact.**
- Builder version `0.18.0`.

## Consequences

- On four product keywords the facts went from 76 to 108. More of them, because a remark on each product is its own
  fact, and because remarks that used to blur together are now told apart. On ten how-to keywords 358 became 359.
- A sentence with no heading of its own that says "it" after another noun is still kept ("Nearly every bookkeeper works
  with it").
- Answers that give one product two names ("Kayano 33", "Gel-Kayano") back each other only when one name holds the other.
