# 0010: The brand in the product

Status: accepted, 2026-12-13

## Context

The brand is settled: ink on a white page, one flat highlighter pink, and the
name set in Bricolage Grotesque with the loop as its O. The app was built on
the Inset tokens with placeholder colours and a letter in a tile for a logo.

## Decision

- **Tokens only.** The brand replaces the values of the Inset tokens in
  `frontend/src/styles/inset.css`, light and dark. Layouts, components and
  radii do not change.
- **Pink means the brand, nothing else.** `--hl` is the highlighter pink and
  is always a flat fill with `--hl-ink` on it: no gradient, glow or shadow.
  `--brand` is the darker pen pink for thin lines, focus rings and the
  target mark.
- **Score states are three highlighter pens.** In range is green, below is
  yellow, above is orange, with ink text. In dark they are a soft wash with
  the pen colour as text. Pink is never a score colour. Each state also
  carries a cue that is not colour (a label, a count against a range, or a
  position on a track), so the colours are never the only signal.
- **The name alone in the header.** `Logo` renders the name with the loop as
  its O. The loop on its own is for the favicon and app icons. The two are
  never set side by side.
- **Bricolage Grotesque** (SIL Open Font Licence 1.1) is used for the name,
  the draft's headings and the score numeral. It is bundled through
  Fontsource like the other fonts, so nothing loads from a third party.
  Inter stays for the interface.
- **The loop is a fixed drawing.** Its path lives in
  `frontend/src/brand/loop.ts` and is copied from the brand kit, not redrawn.
- **State colours on a light surface are darker than the chip fills.** In
  the light theme `--good`, `--warn` and `--over` are used as text and small
  marks, so they are set to reach 4.5 to 1 on white. The chip fills and the
  dark theme keep the brand values.
- **A term chip explains itself in words.** Hover or keyboard focus shows one
  sentence with the target range and the current count, and the same sentence
  is the chip's accessible name. Colour is never the only cue, so the chips
  carry no extra tick or icon.
- **The toggle keeps a white knob on pink.** It matches the logo, which sets
  the same pair together.

## Consequences

- New screens use the tokens and get the brand for free.
- A new colour for a new meaning needs a token and a line here first.
- The product is described as a content editor.
