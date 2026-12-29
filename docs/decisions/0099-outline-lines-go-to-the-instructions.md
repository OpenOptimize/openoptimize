# 0099: Lines from the outline go to the instructions

**Status:** accepted (2026-12-29). Does not change [0017](0017-outline-is-evidence.md).

## Context

The outline shows what ranking pages cover and what people ask. Handing any of
it to a writer meant copying it by hand.

## Decision

- Each question and heading in the Outline view has **Add to instructions**, for
  people who may change the instructions.
- **The app still plans no outline, and nothing here is scored** (0017). A person
  picks each line, and no language model is involved.
- Lines go in a bulleted list under one **Cover these** heading, in the order
  picked. The heading is found by its words wherever the person has moved it, and
  made at the end when there is none. A line already under it is not added again,
  compared without regard to case or spacing.
- It is ordinary writing in the instructions. Nothing else records what was
  picked, so it can be edited or deleted there, and it saves, undoes and meets a
  newer copy exactly as typing does.

## Consequences

- Renaming the heading means the next line starts a new **Cover these**.
- A line the person rewords can be added again.
