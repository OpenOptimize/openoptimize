# 0025: Keyboard, screen reader and narrow-window behaviour

**Status:** accepted (2026-12-16)

## Context

Issue #68 asked for one pass over every screen before 1.0: usable by keyboard,
named controls, announced status changes, readable contrast in both themes,
and an editor that works at 1024 px wide. The audit found names, labels and
contrast already in order. What was missing needed a few choices that a
contributor would otherwise have to guess at.

## Decision

- **Three widths.** From 1280 px up the app is as it was. Below 1280 px the
  menu becomes a rail of icons, so the writing page keeps its width; each icon
  keeps its name for screen readers and as a tooltip. Below 1024 px the brief
  no longer sits beside the page: it is a drawer that slides over it, closed
  to begin with, opened by the same "Show brief" button. `useNarrow` in
  `frontend/src/lib/page.ts` is the one place that width is read in code;
  everything else is Tailwind's `max-xl:`, `max-lg:`, `max-md:` and `max-sm:`.
- **Under 640 px the menu is a drawer** (#269, 2026-12-20). A rail of icons
  took about a seventh of a phone's width, and writers rarely need the menu
  mid-draft. The rail is not drawn; a Menu button at the left of the app bar
  opens the same items, with their labels, from the left. It behaves like
  the brief's drawer below and closes when an item is chosen. The logo
  shrinks to its loop beside the button.
- **From 1280 px up the full menu folds to the rail by hand** (#272,
  2026-12-20), by a button at its foot or ⌘ \ (Ctrl \ off a Mac), and the
  choice is kept per browser under `openoptimize.menu`. Below 1280 px the
  rail is the only form, so the button is not shown and the keys do nothing.
  With Shift, the same keys are left for focus mode (#271).
- **A drawer is not a modal.** It takes focus when it opens, closes on
  Escape or a click outside, and hands focus back to the button that opened
  it. Focus is not trapped inside, because the brief's own dialogs and
  popovers open from within it and manage focus themselves.
- **A problem interrupts; everything else waits.** `Notice` with
  `tone="over"`, and any other error message, has `role="alert"`. Progress,
  counts and the save state have `role="status"`. New messages follow the
  same rule.
- **Every screen names its tab.** `Head` does it for screens that use it;
  the others call `useTitle`. The form is "People · OpenOptimize", and the
  editor uses the brief's keyword.
- **Wide lists scroll sideways.** The briefs list keeps its column widths
  under a minimum and scrolls, in place of squeezing the keyword to nothing.
- **A skip link is the first stop** on signed-in screens and jumps to
  `<main>`.
- **Small targets get a larger hit area, not a larger look.** The toggle
  stays 34 by 20 px and takes clicks over 34 by 24 px.

## Consequences

- No new colours, fonts or radii: the audit measured every text and state
  colour at 4.5:1 or better in both themes, so the tokens are unchanged.
- Phone widths are usable but were not the target. The toolbar scrolls
  sideways and the word count gives way to the save state below 640 px.
- Each brief link names the brief and includes its status, writer, word count,
  score or progress, and update time. The row actions remain separate buttons.
- Screens other than the editor have not been checked at phone widths:
  issue #111.
