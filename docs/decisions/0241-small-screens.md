# 0241: How lists, tools and the editor fit a small screen

**Status:** accepted (2027-01-02).

## Context

On a phone or a tablet some lists put their buttons out of sight to the side, the tools over a list took half the screen, and with the keyboard up there was hardly room to write. Sizes set for a phone did nothing, because `.btn`, `.nav-item` and `.tool` were outside a cascade layer and beat them.

## Decision

- **A part at rest lives in the components layer,** so a class beside it wins. Hovered, pressed, current and disabled stay outside it, as they look the same everywhere.
- **A list goes narrow by its own width, not the window's** (`components/Rows.tsx`). The menus beside it take up different amounts, so one window width can't say whether the columns fit. Briefs, My briefs, People, tokens and webhooks share it. A narrow row has every part and every button.
- **On a phone, either way up, the card scrolls and not the list** (`components/site/ListTools.tsx`). The title, dates and the less used tools scroll away. Search and Filters stay. This is CSS alone, as drawing the field again would put the keyboard away.
- **While someone writes with a phone's keyboard up, the app's header steps back** (`lib/writing.ts`). On Android the keyboard is asked to make the page shorter (`interactive-widget` in `index.html`), which iPhones don't offer. It waits for the tap that moved the focus to end, as a bar that moves under a finger takes the tap with it. Replace is behind a button in Find.
- **A row of tabs is one row.** It scrolls sideways and the cut edge fades. A browser that can't fade it still scrolls it.
- **A dialog gives the focus back to what opened it,** and its title and Close stay while it scrolls.

## Consequences

- A new list of this kind says how much room its columns need, and names its parts for the rows without headings.
- A keyboard on a real iPhone covers the page where the tests make the window shorter. That needs trying by hand.
