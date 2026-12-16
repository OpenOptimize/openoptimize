# 0009: Structure checks carry weights, and the title counts most

**Status:** accepted (2026-12-14). Updated by [0029](0029-seo-title-and-description.md): new
briefs split 65/10/25 and add four checks for the SEO title and meta
description. Briefs built earlier keep the weights described here.

## Context

The structure part of the score was "checks passed divided by checks". With
four checks and structure at 10 per cent of the score, the keyword in the
title was worth 2.5 points, the same as the subheading count. The title is
the strongest on-page placement for a query, and a draft with no title
scored almost the same as one with a good title.

## Decision

- A check may carry a `weight`. A check without one counts 1, so briefs
  built earlier score exactly as they did.
- New briefs give the title check a weight of 3 and the other three checks 1.
  The title is then half of the structure part: 5 points at the default
  70/20/10 split.
- The 70/20/10 split itself is unchanged. It is stored in each brief and can
  be explored on the Scoring screen.

## Consequences

- The top fix for a draft without the keyword in its title is now worth 5
  points instead of 2.5, so it ranks higher in the list of next actions.
- Two briefs for the same keyword built before and after this change give a
  slightly different structure score. The scorer version (0.2.0) marks it.
- Any check can be re-weighted later without another change to the scorer.

## Considered

- **Raising the structure share** (for example 65/20/15, which would make the
  title 7.5 points). Left alone for now: it shifts every score, and term
  coverage is the part with evidence behind it.
- **A separate title score.** More to explain for little gain.
