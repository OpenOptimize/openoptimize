# 0045: Layout tests in a real browser

**Status:** accepted (2026-12-20)

## Context

The frontend tests run in Vitest with jsdom, which does not lay a page out.
It cannot tell whether a button is clipped, whether a panel can be scrolled,
or whether a list fits the window. Review rounds at phone widths (#111, #157,
#164, #176) kept finding exactly those bugs after the jsdom tests had passed.
Issue #179 asked for tests that run in a real browser.

## Decision

- **Playwright Test** (`@playwright/test`, Apache-2.0) drives headless
  Chromium. Its browser download is Chromium's headless shell, under
  Chromium's own BSD-style licence. Playwright also downloads its own build
  of FFmpeg (LGPL-2.1), which it uses only to record test videos; it is
  installed unmodified as its own program, as record 0026 allows. Neither is
  shipped with the app.
  Vitest's browser mode was the other choice; it renders one component at a
  time, and these bugs come from whole screens: the menu, the editor, the
  drawer and a dialog together.
- **The real app, a stand-in API.** The tests load the app from Vite and
  answer every `/api` request inside the browser, from
  `frontend/e2e/mock-api.ts`. No Django, no database, no search keys, and
  nothing can cost money. A request the stand-in does not answer fails the
  test, so a new API call cannot quietly reach a real server. So does any
  request for another site, which is also refused, and Vite's own `/api`
  pass-through points at a closed port.
- **Scroll like a person.** Playwright's own clicks scroll an element into
  view by script, which works even inside a box that clips it. The tests
  scroll with the mouse wheel first, then check the element is on screen and
  is what a click at its middle would hit.
- **Viewports from #179:** phones at 360, 375 and 390 px, a tablet at 640 px,
  and desktops at 1366 × 768 and 1440 × 900.
- **A bug found and not fixed here is an expected failure** (`test.fail`)
  that names its issue and checks only the broken part. The rest of that
  screen is checked in a test of its own, so an unrelated break cannot hide
  behind the expected failure. When the fix lands, the test starts passing,
  which Playwright reports as a failure until the mark is removed.
- **No retries.** A test that passes only some of the time fails the run.
- **Files end in `.pw.ts`**, under `frontend/e2e/`, so Vitest does not pick
  them up. `npm run check` and CI run them; CI caches the browser by
  Playwright version.

## Consequences

- `npm run setup` downloads the headless browser (about 100 MB). On Linux it
  also needs system libraries, installed once as root; the dev container
  does this.
- A screen that adds an API call needs an answer for it in `mock-api.ts`.
- Layout is tested in Chromium. The focus-mode tests also run in WebKit, Safari's
  engine (#316), in CI and locally with `E2E_WEBKIT=1`. It is opt-in locally
  because its system libraries are many and need root to install. Playwright's
  WebKit is its own build (LGPL-2.1 and BSD parts), downloaded and run as a
  separate program, never shipped or copied into the repository.
- Playwright's WebKit is not Safari: it keeps no shortcuts for itself, so what
  Safari does with ⌘⇧\ is not covered. Firefox is not tested.
