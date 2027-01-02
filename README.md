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

## What it does

- **Briefs**: keyword in, brief out in a couple of minutes.
- **Editor**: write against a live score, with next actions and term targets, and see each term marked where you used it.
- **AI search score**: a second score for how well the draft covers what AI answers say about the keyword.
- **Your sites**: see each site's pages with their Search Console figures, and which ones to work on next.
- **Internal links**: see which of your site's pages a draft could link to, and the words to link.
- **WordPress**: send a draft to your site with its images and SEO fields, or update a page that is already there.
- **Writers**: send a link that needs no account. They can write in the browser or in Google Docs.
- **Paste and export**: paste from a word processor or a web page and keep the structure; copy the draft out, or download Markdown, HTML or Word.
- **People**: invite colleagues, clients and writers, and choose what each can do.
- **API, webhooks and AI agents**: build briefs, score drafts and publish from your own tools.

See the [guide](docs/guide/index.md) for how each works, and the [changelog](CHANGELOG.md) for what changed in each release.

## What it does not do yet

- Rank tracking or keyword research beyond your own Search Console queries.
- Briefs in languages other than English.
- Single sign-on, and https without a proxy or tunnel in front.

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

To add colleagues, open **Settings → People** and choose **Invite**: you get a link to
send them, or email it if you have added mail settings (see
[People and accounts](docs/guide/people.md)). If the only owner forgets their
password, make a reset link from the server:

```bash
docker compose exec web python manage.py reset_link you@example.com
```

The first `docker compose up` pulls the latest published release from
`ghcr.io/openoptimize/openoptimize`. Your briefs live in a Docker volume and
survive restarts. The `.env` you copied sets `OPENOPTIMIZE_BIND=127.0.0.1`, so
the app listens on this machine only and is not exposed to other machines on
your network. To use another port, set
`OPENOPTIMIZE_PORT` in `.env`; to listen on another interface (for example on a
LAN), set `OPENOPTIMIZE_BIND=0.0.0.0` (or the interface address, or `::` for
IPv6 as well) in `.env`, and add the address people use to
`DJANGO_ALLOWED_HOSTS`.

### Running a published image

Each release publishes the image to `ghcr.io/openoptimize/openoptimize`, for
amd64 and arm64. With `OPENOPTIMIZE_VERSION` unset, `docker compose up` pulls
and runs `latest` (the latest full release), unless this machine already has
an image tagged `latest`, such as an earlier build from source: then it runs
that one (from 1.5.0 with a warning, as below). To pin a specific version, pick
one from the
[releases page](https://github.com/OpenOptimize/openoptimize/releases) and set
`OPENOPTIMIZE_VERSION` in `.env` to its number without the `v` (for example
`1.0.0`), then:

```bash
docker compose pull --policy always
docker compose up -d --no-build
```

`--no-build` makes a mistyped version fail loudly instead of quietly building
from your checkout. You still need `compose.yaml` and `.env` from the
repository. To build from a local checkout instead of pulling, set
`OPENOPTIMIZE_VERSION=dev` in `.env` and run `docker compose up --build`, so
your build is never tagged `latest`.

`--policy always` replaces an image already on this machine under the same
tag, such as a local build tagged `1.0.0`. A plain `docker compose pull` skips
it.

From 1.5.0, each time it starts, the app writes a line saying which image it
is (see `docker compose logs web`): the release number for a published image,
or a warning for a local build that isn't tagged `dev`. If you see that warning
and meant to run a release, set `OPENOPTIMIZE_VERSION` to a release in `.env`,
and in your shell if you exported it there (or remove it for `latest`), then
run the two commands above.

### Upgrading

1. Read the [changelog](CHANGELOG.md) for the version you are moving to.
2. Back up the database (see below).
3. If you pinned `OPENOPTIMIZE_VERSION` in `.env`, change it to the new version
   (leaving it unset follows `latest`).
4. Pull and restart (`--policy always` so an image you already have under
   the same tag is replaced):

```bash
docker compose pull --policy always
docker compose up -d
```

The app updates the database itself as it starts. Your briefs, drafts, images
and accounts stay as they were. A brief keeps the terms and ranges it was
built with until you rebuild it.

If you build from the repository instead, `git pull` and then
`docker compose up --build -d`.

To go back, restore the backup and set the old version. A database that a
newer version has updated is not guaranteed to work with an older one.

Running it on a server, behind https, needs a few more settings. See
[Serving over https](#serving-over-https) and `.env.example`.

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

Load the file. This replaces the whole database in one step, even when an
older version made the file. If the file can't be read in full, or anything
in it fails, nothing changes and the command says what went wrong:

```bash
docker compose exec -T db sh -c 'f=$(mktemp) && pg_restore --no-owner -f "$f" && psql -U openoptimize -d openoptimize -1 -v ON_ERROR_STOP=1 -q -o /dev/null -c "DROP SCHEMA public CASCADE" -c "CREATE SCHEMA public AUTHORIZATION pg_database_owner" -c "GRANT USAGE ON SCHEMA public TO PUBLIC" -f "$f"; s=$?; rm -f "$f"; exit $s' < openoptimize.dump
```

```bash
docker compose start web worker
```

The `data` volume holds the page and search caches and a generated secret
key. Losing the key signs everyone out, and **Shared links** can no longer copy
share links made before: they still open, but to send one again you end it and
make a new one. Webhooks made before stop sending until you make them again.
To keep the key, set `DJANGO_SECRET_KEY` (or `OPENOPTIMIZE_LINK_KEY` for
links and webhooks alone) in `.env` and back up `.env` apart from the
database. If you already use the generated key, set it to that same value (read it with
`docker compose exec web cat /data/secret_key`): a new value counts as a change. See the install guide's "The encryption key".

### Serving over https

Local-only installs keep working at <http://localhost:8000> with
`docker compose up`. To share briefs with external writers or connect tools that
need an `https://` address, serve OpenOptimize over https.

**Recommended: Cloudflare Tunnel** (no open inbound ports or manual TLS
certificates):

1. In the Cloudflare Zero Trust dashboard, create a tunnel and add a public
   hostname (for example `briefs.example.com`) pointing to `http://web:8000`
   (service type `HTTP`, URL `web:8000`). Copy the tunnel token.
2. Add the token and the https settings to `.env`:

   ```dotenv
   CLOUDFLARE_TUNNEL_TOKEN=your-tunnel-token
   DJANGO_ALLOWED_HOSTS=briefs.example.com,localhost,127.0.0.1
   DJANGO_CSRF_TRUSTED_ORIGINS=https://briefs.example.com
   OPENOPTIMIZE_SECURE_COOKIES=true
   OPENOPTIMIZE_TRUSTED_PROXIES=1
   ```

   Keep `localhost,127.0.0.1` in `DJANGO_ALLOWED_HOSTS` so Docker's health
   check can still reach the app.

3. Start the stack with the `tunnel` profile:

   ```bash
   docker compose --profile tunnel up -d
   ```

**Your own reverse proxy:** If you already run Caddy, nginx or a load balancer,
keep starting OpenOptimize without `--profile tunnel` (`docker compose up -d`),
proxy to `http://127.0.0.1:8000`, and set the four https settings above in
`.env` (matching `OPENOPTIMIZE_TRUSTED_PROXIES` to the number of proxies in
front). If your reverse proxy runs on another machine, or in its own container
(proxying to `172.17.0.1:8000` or `host.docker.internal:8000`), set
`OPENOPTIMIZE_BIND` in `.env` (for example `0.0.0.0` or the server's private
address) so it can reach port 8000.

See the [install guide](docs/guide/install.md#running-it-on-a-server) for the
full walkthrough.

### Before you put it on the internet

- Create the first account right away: whoever reaches a new install
  first becomes its owner.
- Serve it over https — using the `tunnel` profile above or your own reverse
  proxy — and set `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`,
  `OPENOPTIMIZE_SECURE_COOKIES` and `OPENOPTIMIZE_TRUSTED_PROXIES` as
  `.env.example` describes.
- `.env.example` binds the web port to `127.0.0.1`, so a fresh install is not
  reachable from other machines until you put a tunnel or reverse proxy in
  front, or set `OPENOPTIMIZE_BIND`.
- The database is not published outside Docker. If you change that, change
  its password in `compose.yaml` first.
- Read [SECURITY.md](SECURITY.md) for what the app protects and what it
  leaves to you.

### Working on the code

[CONTRIBUTING.md](CONTRIBUTING.md) covers running the backend, the worker and
the frontend without Docker.

## User guide

The guide for people using OpenOptimize is in [`docs/guide`](docs/guide) and is
published at <https://docs.openoptimize.io/>.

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
with a plain request, and [Google's Natural Language service](https://cloud.google.com/natural-language)
for words to add to a brief. You supply your own keys; see `.env.example`.

## License

MIT, except the [`ee/`](ee) directory, which is reserved for commercially
licensed features and is currently empty. See [LICENSE](LICENSE).

## Contributing

Issues and pull requests are welcome. Start with
[CONTRIBUTING.md](CONTRIBUTING.md). Security problems go through the private
process in [SECURITY.md](SECURITY.md).
