<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme-banner-dark.png">
    <img src=".github/assets/readme-banner-light.png" alt="OpenOptimize" width="800">
  </picture>
</h1>

An open-source SEO content editor with a score you can see inside.

Enter a keyword and OpenOptimize reads the pages that rank for it, builds a
brief of the terms and structure they share, and scores your draft out of 100
as you write. Click the score or any term to see which pages use it, how
often, how much it weighs and what range you are aiming for. The same draft
always gets the same score.

> **Status: pre-release.** The first release is being built in the open. Follow
> the [milestones](https://github.com/OpenOptimize/openoptimize/milestones) to
> see what is planned and what has landed.

## What the first release covers

- **Briefs**: keyword in, brief out in a couple of minutes.
- **Editor**: write against a live score, with next actions and term targets, and see each term marked where you used it.
- **Images**: upload, paste or drop an image into a draft, then describe, caption, resize and align it. Uploads are kept in your own database.
- **Shared writer links**: send a writer a link that needs no account.
- **Scoring explorer**: every number and term explained, with its evidence.
- **Paste and export**: paste from a word processor or a web page and keep the structure; copy the draft out as rich text, or download Markdown, HTML or Word.

## Quick start

You need [Docker](https://docs.docker.com/get-docker/) and a
[DataForSEO](https://dataforseo.com) account for search results.

```bash
git clone https://github.com/OpenOptimize/openoptimize.git
cd openoptimize
cp .env.example .env    # then add your DataForSEO API login and password
docker compose up
```

Open <http://localhost:8000>. The first visit asks you to create the account
that owns the install. Then choose **New brief**, enter a keyword and wait a
couple of minutes while the ranking pages are read.

To add colleagues, open **People** and choose **Invite**: you get a link to
send them (OpenOptimize sends no email). If the only owner forgets their
password, make a reset link from the server:

```bash
docker compose exec web python manage.py reset_link you@example.com
```

The first `docker compose up` builds the image, which takes a few minutes.
Your briefs live in a Docker volume and survive restarts. To use another
port, set `OPENOPTIMIZE_PORT` in `.env`.

### Running a published image

Tagged releases publish the image to `ghcr.io/openoptimize/openoptimize`, for
amd64 and arm64, so an install can pull it instead of building it. There is no
release yet; until the
[releases page](https://github.com/OpenOptimize/openoptimize/releases) lists
one, build as above. Once it does, set `OPENOPTIMIZE_VERSION` in `.env` to a
release number without the `v` (or to `latest`), then:

```bash
docker compose pull
docker compose up --no-build
```

You still need `compose.yaml` and `.env` from the repository.

Running it on a server, behind https, needs a few more settings. They are
described in `.env.example`.

### Backing up and restoring

Everything you made is in the database: briefs, drafts, uploaded images,
people and links. One file holds all of it:

```bash
docker compose exec -T db pg_dump -U openoptimize -Fc openoptimize > openoptimize.dump
```

To restore, on the same install or a new one that has been started once:

```bash
docker compose stop web worker
```

```bash
docker compose exec -T db pg_restore -U openoptimize -d openoptimize --clean --if-exists --no-owner < openoptimize.dump
```

```bash
docker compose start web worker
```

The `data` volume holds only the page and search caches and a generated
secret key. Losing it costs nothing but a fresh sign-in for everyone and a
re-read of pages the next time a brief is built.

### Before you put it on the internet

- Create the first account straight away: whoever reaches a new install
  first becomes its owner.
- Serve it over https from a reverse proxy, and set `DJANGO_ALLOWED_HOSTS`,
  `DJANGO_CSRF_TRUSTED_ORIGINS`, `OPENOPTIMIZE_SECURE_COOKIES` and
  `OPENOPTIMIZE_TRUSTED_PROXIES` as `.env.example` describes.
- The database is not published outside Docker. If you change that, change
  its password in `compose.yaml` first.
- Read [SECURITY.md](SECURITY.md) for what the app protects and what it
  leaves to you.

### Working on the code

[CONTRIBUTING.md](CONTRIBUTING.md) covers running the backend, the worker and
the frontend without Docker.

## User guide

The guide for people using OpenOptimize is in [`docs/guide`](docs/guide) and is
published at <https://openoptimize.github.io/openoptimize/>.

## How the score works

The method is written down in [`docs/methodology`](docs/methodology), with
sources, and the code that computes it is in
[`packages/scorer`](packages/scorer). There is one implementation of the
score. It runs in your browser while you type and again on the server when a
draft is saved.

The score is feedback on coverage, not a prediction of rankings.

## Bring your own data keys

OpenOptimize uses [DataForSEO](https://dataforseo.com) for search results, and
optionally [Firecrawl](https://firecrawl.dev) for pages that cannot be read
with a plain request. You supply your own keys; see `.env.example`.

## Licence

MIT, except the [`ee/`](ee) directory, which is reserved for commercially
licensed features and is currently empty. See [LICENSE](LICENSE).

## Contributing

Issues and pull requests are welcome. Start with
[CONTRIBUTING.md](CONTRIBUTING.md). Security problems go through the private
process in [SECURITY.md](SECURITY.md).
