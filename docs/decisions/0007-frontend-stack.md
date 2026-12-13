# 0007: Frontend stack and what was carried over from the design work

**Status:** accepted (2026-12-12)

## Context

The look was chosen before any product code existed: "Inset", a dark frame
with floating rounded panels and a white writing page, built as a clickable
sandbox. The app had to carry that look over rather than redraw it.

## Decision

- **React 19, Vite, Tailwind 4, Tiptap 3.** Components come from shadcn's
  Base UI set, copied into `frontend/src/components/ui` as shadcn intends.
- **Tokens first.** Every colour, font and radius lives in
  `frontend/src/styles/inset.css`. `base.css` holds structure for the draft
  and the evidence panels and reads only those tokens. A new screen is built
  from these; a new value means a new token and a reason.
- **One score in the browser.** The editor imports `@openoptimize/scorer`
  straight from the workspace and runs it in a Web Worker
  (`frontend/src/score`), so typing never waits on scoring. The frontend holds
  no scoring or term-matching code of its own.
- **React Router** in library mode for the handful of screens. No data
  fetching library: a forty-line `useLoad` hook covers loading, errors and
  polling while a brief builds.
- **Draft saves** are debounced and carry the draft's revision. A tab that is
  behind gets told to reload instead of overwriting newer work.
- **Export** to Markdown is a small serialiser of the editor's document
  (`frontend/src/lib/export.ts`); HTML comes from the editor itself.
- **Fonts and icons.** Inter, Geist Mono and Bricolage Grotesque (SIL Open
  Font Licence 1.1; Bricolage Grotesque was added with the brand, record 0010),
  bundled through Fontsource so nothing loads from a third party at run time.
  Lucide icons (ISC). The OFL covers the font files only and places no
  condition on the software that bundles them.
- **The menu shows only what exists.** Later tools get a menu entry in the
  pull request that builds them.

A licence check of the frontend's shipped dependencies on 2026-12-12 found
MIT, ISC, Apache-2.0 and the two OFL fonts. Bricolage Grotesque, added on
2026-12-13, is the third.

## Consequences

- A contributor changing the look edits one file of tokens.
- A scorer change shows up in the browser, on the server and in the builder
  from the same commit.
- Left out of the first release although the sandbox drew them: link expiry
  dates and saving custom score weights. Each needs backend work that has not
  been designed yet. Choosing which ranking pages a brief reads and "also
  cover" keywords were added later (record 0011).
