# 0235: The workspace's name, logo and color on what it shares

**Status:** accepted (2026-12-31). Refs #80. Builds on [0232](0232-links-to-a-sites-figures.md) and [0233](0233-reports-on-a-site.md).

## Context

People who send a report to a client want it to look like theirs. AGENTS.md keeps the app's own look to its tokens, so this has to stay on what is shared.

## Decision

**A workspace sets a name, a logo and one color**, in Settings. Nothing is shown until something is set. They go on links to a site's figures and on reports, at once, on ones already sent
and ones with fixed figures too. The app itself, briefs and chart pictures keep the usual look. It is part of the free core.

**The color can always be read.** It takes the place of the brand color inside a link or report, and no other token. Each theme gets the color itself if its contrast with the panel is
at least 4.5 to 1 ([WCAG 2.2, 1.4.3](https://www.w3.org/TR/WCAG22/#contrast-minimum)), or else the nearest darker or lighter shade that has it. Settings says when that happens.

**A logo is drawn again** as a PNG of at most 640 by 160 pixels, with its empty edges cut off. So nothing that was in the file but its pixels is kept. Its color profile is applied and dropped, and what was rubbed out leaves no color behind. SVG isn't taken, as it can carry script. A logo of the
panel's own tone gets a tile of the other tone behind it.

**The logo is sent inside the answer**, not at an address of its own. So it is behind the link's password like everything else, and there is no address that would show it after a link ends.

**A locked link says nothing of whose it is.** The mark "Made with OpenOptimize" stays a separate choice on each link and report.

## Consequences

- One brand for each workspace. An agency with a workspace for each client sets it in each.
- The name, color and logo are in a workspace's export, and are deleted with it.
