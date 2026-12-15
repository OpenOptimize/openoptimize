# 0022: The user guide is Markdown built with Starlight on GitHub Pages

**Status:** accepted (2026-12-15)

## Context

The Docs link in the app went to the methodology file, which is written for
contributors. People using the product need a guide they can read before they
install anything, and a page in it should be fixed with an ordinary pull
request.

## Decision

- **The guide is Markdown in `docs/guide/`.** It reads on GitHub as well as on
  the site. Pages link to each other with ordinary relative links
  (`install.md`); a small plugin in `docs-site/src/guide-links.mjs` rewrites
  them for the site.
- **The generator is [Starlight](https://starlight.astro.build) (Astro), MIT.**
  It gives a sidebar and built-in search (Pagefind) with no service behind
  them, and publishes static files. No hosted documentation product.
- **The site lives in `docs-site/`, outside the npm workspaces.** It has its
  own `package.json` and lock file. The app's `npm ci`, typecheck, tests and
  build do not install or build Astro, and the existing CI is untouched. The
  cost is a second install for anyone editing the site.
- **It publishes to GitHub Pages** at `https://openoptimize.github.io/openoptimize/`
  through `.github/workflows/docs.yml`: a build on pull requests that touch the
  guide or the site, and a deploy from `main`. A custom address (a `docs.`
  subdomain) can follow. It needs a DNS record only the maintainer can add, and
  then `site` and `base` in `docs-site/astro.config.mjs` change.
- **The build fails on a broken link**, using `starlight-links-validator` (MIT).
- **Brand.** Ink `#111111` on white with one flat pink `#ff3f9b`, Bricolage
  Grotesque for headings and Inter for text, from the same
  `@fontsource-variable` packages the app uses (SIL OFL). Links are ink with a
  pink underline, because pink text on white is too faint to read.
- **`docs/decisions/` and `docs/methodology/` are not published as pages.** The
  guide links to them on GitHub. The methodology stays the written authority;
  the guide's score page says the same thing in plain words.

## Consequences

- A fix to a guide page is a pull request on one Markdown file.
- The guide and the app can drift. A pull request that changes what a screen
  does should change the guide page in the same pull request.
- An install with no internet access cannot open the guide from the app. The
  Markdown ships in the repository.
- Pages must be switched on once in the repository settings before the first
  deploy works.
