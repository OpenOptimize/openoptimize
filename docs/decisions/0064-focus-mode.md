# 0064: Focus mode on the editor screen

**Status:** accepted (2026-12-21). Refs #271. Builds on [0025](0025-keyboard-screen-reader-and-narrow-windows.md)
(the drawer and the keyboard), the score chip from #270 and the Brief | Properties switch in
[0061](0061-properties-pane.md).

## Context

Writing wants the whole window. The app's frame (the app bar, the menu, the breadcrumb and the brief panel) takes
room at every width, most of all on a phone. Several things had to be settled: what goes and what stays, how the
brief is reached with its panel gone, how focus mode is left, and how it is kept apart from the browser's own full
screen.

## Decision

- **Our own layout, not the browser's full screen.** iPhone Safari does not allow full screen for a page, and a
  page that leaves full screen on Escape would fight our own Escape. Nothing fades in or out: what is shown stays.
- **What goes is not drawn.** The app bar, the menu (rail, full menu or drawer button), the breadcrumb, the Done
  button, Export and the brief panel are left out of the page, so a keyboard or screen reader cannot land on them.
  The skip link stays. The page card keeps the frame's 8 px on every side.
- **One slim bar**: Leave focus (with an `Esc` hint from 640 px up), the keyword, the save state, the score chip
  and, from 640 px up, the word count. The formatting tools, find and replace, the terms toggle, the page colour
  and every alert stay as they are.
- **The brief is the phone's drawer at every width.** The score chip opens it, always on Brief, as it does under
  1024 px (0061). The Brief | Properties switch works in it as in the phone drawer. Focus mode stores nothing about
  the side panel: the panel's own open or closed is kept for when focus mode ends.
- **Escape closes one thing at a time, from the top**: a popover or menu, then find and replace, then the brief
  drawer, then focus mode. The drawer lies over the page, so while it is open Escape is the drawer's wherever focus
  is: a view open in the brief goes back one step first, as it does in the drawer, then the drawer closes, before
  a find bar under it. Focus in the page stays where it is. The editor reads the key before anything else does,
  because the draft and the writer's brief mark every Escape as handled; a popover, a dialog, the find bar and
  the drawer close themselves when the key is pressed in them.
- **⌘ Shift \\ on a Mac, Ctrl Shift \\ elsewhere**, on the editor screen only. Without Shift the keys fold the menu
  (#272), which rests in focus mode. Shift makes the key `|` on most layouts; the key's place counts only when it
  gives no character, as with the menu's shortcut. Safari on a Mac may keep ⌘⇧\ for its own tab overview; the
  button and Escape work there whatever the browser does with the keys.
- **Remembered per browser** under `openoptimize.focus`, as the menu and the side panel are. Only the editor reads
  it. The editor tells the frame around it while it is on the screen, so leaving the editor puts the frame back
  and every other screen keeps its menu. While a draft loads in remembered focus mode the frame stays away too,
  and an attribute on the page hides it from the first paint, so it never shows and then goes. A shared link's
  own header steps back the same way, so a view-only link can use focus mode too.
- **Said once**, in a status region of its own in the editor bar: "Focus mode on. Press Escape to leave." and
  "Focus mode off." Not in the save state's region, which is read whole with every save.
- **The draft does not move.** The caret (or the first line showing) is kept where it was in the window, once the
  frame has changed and before the window is painted, and kept in sight where the page shrinks under it.
  Pressed from the bar, focus goes to the button that takes its place; focus on something that goes moves there too.

## Consequences

- One drawer, one switch and one chip serve every width; there is no second brief layout to keep in step.
- The frame reads a small store the editor sets. A new screen that wants focus mode sets it the same way.
- Anything new that closes on Escape inside the card must close itself and mark the key handled, or it will be
  closed together with focus mode.
