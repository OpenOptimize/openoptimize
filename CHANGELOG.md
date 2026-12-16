# Changelog

What changed in each release, newest first. Versions follow
[semantic versioning](https://semver.org): a change that needs you to do
something when upgrading raises the first number.

Two numbers move on their own and are listed with each release, because they
decide what a brief and a score mean:

- the **builder** version, which chooses a brief's terms and ranges;
- the **scorer** version, which turns a draft into a score.

A brief keeps the builder version it was built with until you rebuild it.

## Unreleased

Builder 0.6.0, scorer 0.4.0.

### Writing

- Write the SEO title and meta description above the draft, with the length
  to aim for beside each. Downloads carry them: front matter in Markdown, the
  title and description tags in HTML, and the file's properties in Word.
- New briefs score them: the keyword in each and the length of each, worth 15
  points of 100. Structure is now a quarter of the score (65/10/25). Briefs
  built earlier keep their split and checks and score as they did. See
  decision 0029.

### Running it

- **Check this before upgrading.** The web port is now published on
  `127.0.0.1` only, so a fresh install can't be reached from other machines.
  If you reach OpenOptimize from another machine, or through a reverse proxy
  running in its own container (one that proxies to `172.17.0.1:8000` or
  `host.docker.internal:8000`), set `OPENOPTIMIZE_BIND=0.0.0.0` in `.env` before
  you upgrade, and add the address people use to `DJANGO_ALLOWED_HOSTS`.
  Otherwise the proxy returns 502 after the upgrade.
- With `OPENOPTIMIZE_VERSION` unset, `compose.yaml` now uses the `latest`
  published release instead of a local `dev` image. A plain
  `docker compose up` keeps whichever `latest` it already has; run
  `docker compose pull` to move to a newer release. If you build from a
  checkout, set `OPENOPTIMIZE_VERSION=dev` in `.env` so your build is never
  tagged `latest`.
- An optional Cloudflare Tunnel service under the `tunnel` profile
  (`docker compose --profile tunnel up -d`) serves OpenOptimize over https
  without opening inbound ports. The install guide has an https walkthrough.

### Google Docs sidebar

- A Google Docs add-on (`packages/google-docs`) scores the open Google Doc
  against a brief, using a share link, and syncs the draft back to
  OpenOptimize. There is a page for it in the user guide.

## 1.0.0

The first public release. Builder 0.5.2, scorer 0.3.2.

### Briefs

- Enter a keyword, a country and a device, and OpenOptimize reads the pages
  that rank and builds a brief of the terms and structure they share.
- Add "also cover" keywords. Each gets its own search, with the same country
  and device, and its pages feed the same brief.
- Choose which of the found pages a brief reads, before it is built or after.
- Leave a term out of a brief, or add one of your own.
- See the questions and headings the ranking pages use, and add one to your
  draft as a heading.
- Find, sort, rename, duplicate and delete briefs.

### Editor

- Write against a score out of 100 that updates as you type, with the next
  actions that would raise it most.
- Headings from H1 to H6, lists, quotes, tables, links, highlight, code and
  horizontal rules, with find and replace.
- Upload, paste or drop images, then describe, caption, resize and align them.
  Location and camera details are removed from an image as it is uploaded.
- See each brief term marked where you used it, and step through its uses.
- Paste from a word processor or a web page and keep the structure.
- Copy the draft out as rich text, or download Markdown, HTML or Word.
- A light or dark writing page, separate from the app's theme.

### Scoring

- Every number is explained: which pages use a term, how often, how much it
  weighs and the range you are aiming for.
- The same draft always gets the same score. Nothing in the score uses a
  language model, a clock or the network.
- The method is written down in `docs/methodology/`.

### Sharing and accounts

- Send a writer a link that needs no account, to view or to write.
- Invite colleagues with a link, as an owner or a member. No email is sent.
- Reset a password with a link an owner makes, or from the server.
- Sign-in attempts are limited per address and per account.

### Running it

- `docker compose up` runs the app, its worker and Postgres.
- Tagged releases publish an image for amd64 and arm64 to
  `ghcr.io/openoptimize/openoptimize`.
- A user guide at <https://docs.openoptimize.io>.
- Works by keyboard, names its controls for screen readers, and fits windows
  down to tablet width.
- A sample brief that needs no keys, for trying the app or working on the
  code: `python manage.py sample`.

### Not in 1.0

- Writing in Google Docs with the brief beside it.
- A score for AI search.
- Keyword research, Search Console and rank tracking.
- Pages in languages other than English.
- Email of any kind, single sign-on, and https without a reverse proxy of
  your own.
- Phone layouts other than the editor.

These are tracked in the
[After 1.0 milestone](https://github.com/OpenOptimize/openoptimize/milestones).
