# 0230: A chart becomes a picture in the browser

**Status:** accepted (2026-12-31). Refs #80. Builds on [0010](0010-brand-in-the-product.md) and
[0113](0113-the-search-console-screen.md).

## Context

People put a chart in a slide, a report or a message by taking a screenshot. That loses the dates, the comparison and where the
figures came from, and can show more than was meant. A picture people are glad to share is also how others
find out about a free tool.

## Decision

- **It is drawn on a canvas in the browser**, from figures already on the screen. Nothing is sent to us or to anyone else, and
  the server has no part in it. Turning the page's own SVG into a picture was the other choice: a browser won't load the
  app's fonts inside one, and a chart sized for its panel makes a poor slide.
- **One file draws every picture.** A chart describes itself as a `Picture` (`frontend/src/lib/picture.ts`): a title, dates,
  figures and lines. `ChartPicture` is the button and the dialog. `SearchPicture` fills in the description from Search Console figures. A new
  chart needs a description and nothing else.
- **It says what a screenshot leaves out:** the site, the dates, the dates compared, what the figures were narrowed to, the
  source, which days may still change, that a gap is a day without figures, that a point is a week, and that a week is missing days. With uneven dates it gives the earlier figure and doesn't
  call the change a gain or a loss, as the screen does.
- **A number is never cut short.** Figures are set smaller, then in fewer columns, and then without the earlier figure, until each fits whole.
- **Hide the site** leaves out its name and icon, and the page or query where the title has one, because either can name the
  site. The file's name and the description for screen readers follow. A title someone writes is theirs, and stays.
- **"Made with OpenOptimize" is on by default**, with a switch beside the picture. Everything chosen, that switch included, is
  kept in the browser.
- **The colors are the app's own**, copied into the code because a canvas can't read the tokens of the theme that isn't
  showing. A test fails if the two differ.

## Consequences

- Copying a picture needs https or localhost, which is the browser's rule. Elsewhere the dialog offers the download and says why.
- Letters the app's fonts don't have are drawn in the system's own, so a picture can differ a little between computers.
- Only charts with lines over time can be described so far. Another kind of chart needs a way to draw it in `picture.ts`, and then
  has the shapes, styles and switches too.
