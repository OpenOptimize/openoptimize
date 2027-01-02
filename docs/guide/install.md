---
title: Install and first run
description: Run OpenOptimize with Docker Compose, add your search key and create the first account.
---

OpenOptimize runs from one command with Docker. You need
[Docker](https://docs.docker.com/get-docker/) and a
[DataForSEO](https://dataforseo.com) account.

## Install

```bash
git clone https://github.com/OpenOptimize/openoptimize.git
cd openoptimize
cp .env.example .env
```

Open `.env` and fill in the two search keys (see below). Then start it:

```bash
docker compose up
```

The first start pulls the latest published image from
`ghcr.io/openoptimize/openoptimize`. When it is ready, open
`http://localhost:8000`. Your briefs live in a Docker volume and survive
restarts.

The `.env` you copied sets `OPENOPTIMIZE_BIND=127.0.0.1`, so the web port
listens on this machine only and other machines on your network cannot reach it. To use another port, set `OPENOPTIMIZE_PORT` in
`.env`. To listen on another network interface, set `OPENOPTIMIZE_BIND=0.0.0.0`
(or a specific address, or `::` for IPv6 as well) in `.env`, and add the address
people use to `DJANGO_ALLOWED_HOSTS`. To pin a specific release instead of
following `latest`, set `OPENOPTIMIZE_VERSION` in `.env` (for example `1.0.0`).

## Keys it needs

| Setting | Needed | What it is for |
| --- | --- | --- |
| `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD` | Yes | Search results. Use the API login and API password from your DataForSEO [API access page](https://app.dataforseo.com/api-access), not your account password. |
| `FIRECRAWL_API_KEY` | No | Reading pages that a plain request cannot fetch. OpenOptimize always tries a plain request first. |
| `GOOGLE_LANGUAGE_API_KEY` | No | Adding words Google recognizes on the ranking pages to a brief's terms. See [Google language data](#google-language-data). |
| `GOOGLE_CRUX_API_KEY` | No | A site's Core Web Vitals. Free. See [Core Web Vitals](#core-web-vitals). |
| `OPENOPTIMIZE_CACHE_BACKEND` | No | Where searches, answers and pages are cached so nothing is paid for twice. `disk` (the default) keeps them with the app's data. `s3` keeps them in S3-compatible storage that several servers can share; set `OPENOPTIMIZE_CACHE_S3_BUCKET` too, and the other `OPENOPTIMIZE_CACHE_S3_*` settings in `.env.example` as your storage needs. |

Keep `.env` private and never commit it. Without the DataForSEO keys the
**New brief** page says a brief cannot be built yet. Add the keys and restart.

### Google language data

This is optional. With a Google key, OpenOptimize sends the main text of each
ranking page to Google's Natural Language service when it builds an English
brief. Useful words Google recognizes are added to the brief's terms. Your
draft is never sent to this service.

1. In [Google Cloud](https://console.cloud.google.com/), choose or make a
   project with billing on, and turn on the **Cloud Natural Language API**.
2. Under **APIs & Services → Credentials**, create an API key. Restrict it to
   the Cloud Natural Language API.
3. Put it in `.env` as `GOOGLE_LANGUAGE_API_KEY` and restart.

Google charges by units of 1,000 characters and gives 5,000 units a month free, as
read in December 2026. A brief from ten pages used 142. See
[Google's prices](https://cloud.google.com/natural-language/pricing) for what a unit costs
after that. **Usage and budget** shows how many units the month used, not a price.

**Settings → Scoring** shows whether it is on. The key covers every workspace on
the install and is never shown.

**Adding or removing the key can change a draft's score.** Nothing changes
until a brief is rebuilt. To bring Google's words into an existing brief, open
**Pages** in it and choose **Rebuild brief**.

If Google refuses the key or cannot be reached, the brief is built without it,
and **Pages** says why.

### Core Web Vitals

Optional and free. With a Google key, a site can show
[how fast people find its pages](web-vitals.md), from people using Chrome.

1. In the [Google Cloud console](https://console.cloud.google.com/), make or pick a
   project, and turn on the **Chrome UX Report API**.
2. Under **APIs & Services**, then **Credentials**, create an API key, and limit it to
   the Chrome UX Report API.
3. Put it in `.env` as `GOOGLE_CRUX_API_KEY` and restart.

The key is never shown or logged, and isn't in exports. Google gets the addresses of the
pages in each site someone starts this for, so leave it off for sites whose addresses are
private. All sites share the key and its limit.

### Site icons

This needs no key and is on from the start. Lists of websites, such as a brief's
ranking pages, show each site's icon. Your server asks Google for it once and
keeps a copy, so Google sees the website's name and your server's address, never
who is looking. A site with no icon shows letters of its name.

To ask Google nothing, set `OPENOPTIMIZE_SITE_ICONS=0` in `.env` and restart.
Every site then shows its letters.

### Google's search updates

This needs no key either. Your server reads Google's public list of its
[search updates](changes.md#googles-search-updates) every six hours and sends
nothing about your sites. To turn it off, set `OPENOPTIMIZE_SEARCH_UPDATES=0` in
`.env` and restart.

## Create the first account

The first visit asks you to set up the install:

1. Enter your name, email and a password of at least 10 characters.
2. Name your workspace. The default is "My workspace".
3. Choose **Create account**.

![The Set up OpenOptimize screen on first visit, with fields for your name, email, password and workspace name, and a Create account button.](./images/install-first-account.webp)

That account owns the install. You are signed in at once.

Create it right away. Whoever reaches a new install first becomes its
owner. To add colleagues, see [People and accounts](people.md).

### Create the owner from the server instead

If the install will be reachable from the internet, make the owner from the
server before you open it up, so nobody else can reach the setup page first:

```bash
docker compose exec web python manage.py create_owner --email you@example.com
```

It asks for the password twice and never prints it. Add `--name` and
`--workspace-name` to set them; they default to the start of your email and
"My workspace". To run it from a script, put the password in a file the
container can read and pass `--password-file /path/to/file`. The command takes
no password as an argument, so it never lands in your shell history or the
process list.

The command refuses, and changes nothing, once the install has an owner.

To turn the setup page off altogether, so only this command can create the
owner, set `OPENOPTIMIZE_SETUP_IN_BROWSER=false` in `.env` and restart. Until
the command has run, the page then shows the sign-in form and nobody can sign
in.

## What searches cost

Every brief runs searches on DataForSEO, and DataForSEO charges your account
for each one. A brief costs one search for the main keyword and one for each
extra keyword you add, plus one more when the first results are thin. Reading
the pages themselves costs nothing, unless a page needs Firecrawl.

Each brief also asks ChatGPT and Gemini about its main keyword, six times
each, on their own websites, and asks Google's AI Mode once, all through
DataForSEO. Each answer costs US$0.004, so a brief's answers cost about
US$0.05. The engines decide for themselves whether to search the web, at no
extra charge. DataForSEO does not say what kind of account it asks with, or
exactly which model answers, so the answers may not be exactly what a free
user sees. The brief's data records what its answers cost. The main
keyword's search also waits for Google's AI Overview, which DataForSEO charges
US$0.002 more for (refunded when there is none, or when the overview did not
need the wait); that is counted with the
search, not in the answers' cost.

Checking a draft's AI search score costs about 1 US cent, and about 3 more the first
time on a brief. It only runs when someone presses the button.

With a [Google key](#google-language-data), Google also charges your Google
account for the text it reads, by the 1,000 characters or part of one for each
page. Google sets the price and any free monthly allowance: see its
[pricing page](https://cloud.google.com/natural-language/pricing). Google does
not tell OpenOptimize what a call cost, so it is left out of the totals and the
budget. A page's text is paid for once and then read from the cache.

Every search, page and answer is saved on disk and used again, so building the
same brief again pays nothing for what was saved. A request that failed and
can be retried is asked again, and can be charged again.

**Settings → Usage and budget** shows what each brief and each person has cost this
month, and an owner or admin can set a monthly budget there. See
[Usage and budget](usage.md). To see the server's total per provider from the
saved tally, run this while OpenOptimize is up:

```bash
docker compose exec web python -m engine --spend
```

Your provider's own dashboard is the authority on what you are billed.

## Running it on a server

Local-only installs keep working at `http://localhost:8000` with
`docker compose up`. When you want to share briefs with writers outside your
network or connect tools that need an `https://` address, serve OpenOptimize
over https.

### Cloudflare Tunnel (recommended)

`compose.yaml` includes an optional `cloudflared` service under the `tunnel`
profile. It serves OpenOptimize over https without opening inbound ports on
your server or managing TLS certificates by hand.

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

   Keep `localhost,127.0.0.1` in `DJANGO_ALLOWED_HOSTS` so Docker's health check
   can still reach the app.

3. Start the stack with the `tunnel` profile:

   ```bash
   docker compose --profile tunnel up -d
   ```

   Create the first account before you open the address to anyone: run
   `docker compose exec web python manage.py create_owner --email you@example.com`
   (see [Create the owner from the server instead](#create-the-owner-from-the-server-instead)),
   then open `https://briefs.example.com` and sign in.
   If you want `docker compose up -d` and `docker compose pull --policy always` upgrades to
   include the tunnel without passing `--profile tunnel` each time, add
   `COMPOSE_PROFILES=tunnel` to `.env`.

The tunnel runs a fixed cloudflared release, the one named in `compose.yaml`, so
a pull never brings in a release that has not been tried with
OpenOptimize. To move to a newer one, find its tag in the
[cloudflared releases](https://github.com/cloudflare/cloudflared/releases), set
`CLOUDFLARED_VERSION` in `.env` (for example `CLOUDFLARED_VERSION=2026.12.3`),
then run:

```bash
docker compose --profile tunnel pull cloudflared
docker compose --profile tunnel up -d
```

Then run `docker compose logs cloudflared` and look for "Registered tunnel
connection" lines before you rely on it. To go back, set `CLOUDFLARED_VERSION` to
the earlier tag and run the same two commands. Leave it unset to follow the
version this release of OpenOptimize pins.

### Your own reverse proxy

If you already run a reverse proxy such as Caddy or nginx on the same server,
keep starting OpenOptimize without the `tunnel` profile (`docker compose up -d`),
proxy to `http://127.0.0.1:8000`, and set the four https settings in `.env`
(`DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`,
`OPENOPTIMIZE_SECURE_COOKIES` and `OPENOPTIMIZE_TRUSTED_PROXIES`), setting
`OPENOPTIMIZE_TRUSTED_PROXIES` to the number of proxies in front of the app.
Leave `OPENOPTIMIZE_BIND` at `127.0.0.1`, the value in `.env.example`, so the app
answers only your proxy and not anyone who connects to the port directly.

If your reverse proxy runs on a different machine, set `OPENOPTIMIZE_BIND` in
`.env` (for example `0.0.0.0` or the server's private address) so it can reach
port 8000, and list the proxy's address in `OPENOPTIMIZE_TRUSTED_PROXY_NETWORKS`
unless it is on a private network. Set `OPENOPTIMIZE_BIND` the same way if the
proxy runs in its own container and reaches the app at `172.17.0.1:8000` or
`host.docker.internal:8000`: a container can't reach the host's `127.0.0.1`.

The project's
[security notes](https://github.com/OpenOptimize/openoptimize/blob/main/SECURITY.md)
say what the app protects and what it leaves to you.

## Image size limits

A draft takes images up to 10 MB each, and one brief's images can add up to
250 MB. To change either, set `OPENOPTIMIZE_MAX_UPLOAD_MB` or
`OPENOPTIMIZE_MAX_UPLOADS_MB_PER_BRIEF` in `.env` and restart.

## Room for earlier versions

Earlier versions of each draft are kept in the database until its brief is deleted.
Text written through share links can take up to 250 MB of one brief's history. After
that, saving still works, but fewer of the links' own versions are kept. To change it,
set `OPENOPTIMIZE_MAX_LINK_HISTORY_MB_PER_BRIEF` in `.env` and restart.

## Room for crawlers' requests

Each request from a [crawler](crawlers.md) is kept for 90 days, and daily totals for
good. A log file added by hand can be up to 2,000 MB. To change either, set
`OPENOPTIMIZE_CRAWLER_REQUEST_DAYS` or `OPENOPTIMIZE_CRAWLER_FILE_MAX_MB` in `.env`
and restart. A proxy of your own in front of the app may have a lower limit on
uploads.

## Scoring several sites at once

The worker scores the [pages of one site](site-pages.md#score-your-pages) at a time, so
a second site waits. To score more at once, set `WORKER_SCORE_THREADS` in `.env`, such
as `2`, and restart.

## Asking Google about several sites at once

The worker asks Google whether pages are in its index one at a time, about 2,000 an
hour. With many large sites, set `WORKER_INSPECT_THREADS` in `.env`, such as `2`, and
restart. Each Search Console property still has at most 2,000 a day, which is Google's
limit.

## Load example briefs

A seed file holds briefs and drafts that were built before. Loading one costs
nothing: the briefs are ready at once and nothing is searched or fetched. Each
draft is scored again here. Copy the file into the container, then load it:

```bash
docker compose cp seed.json web:/data/seed.json
docker compose exec web python manage.py load_seed /data/seed.json --workspace default
```

`default` means the only workspace. With more than one, give the workspace's
id. A brief the workspace already has is skipped. Add `--clear` to delete
every brief in the workspace before loading, for example to reset a demo.

### The sample brief, for demos and trials

To show OpenOptimize to someone without spending anything, add the sample
brief and draft to a workspace that already exists. It is built from invented
pages kept in the app, so it makes no searches and costs nothing:

```bash
docker compose exec web python manage.py sample --workspace "My workspace"
```

Give the workspace's name or its id. It never makes an account, and it needs no
development settings, so leave `DJANGO_DEBUG` off on a public install. Running
it again says the sample is already there and adds nothing. Add `--replace` to
delete the sample brief and add it fresh, for example to reset a demo; other
briefs are left alone.

## Back up and restore

Everything you made is in the database: briefs, drafts, uploaded images,
people and links. One file holds all of it:

```bash
docker compose exec -T db pg_dump -U openoptimize -Fc openoptimize > openoptimize.dump
```

This `pg_dump -Fc` file is the recommended backup. A `pg_dumpall` file also
works, but it restores differently: see
[Restoring a `pg_dumpall` backup](#restoring-a-pg_dumpall-backup).

To restore, on the same install or a new one that has been started once,
stop the app:

```bash
docker compose stop web worker
```

Load the file. This replaces the whole database in one step, even when an
older version made the file. If the file can't be read in full, or anything
in it fails, nothing changes and the command says what went wrong:

```bash
docker compose exec -T db sh -c 'f=$(mktemp) && pg_restore --no-owner -f "$f" && psql -U openoptimize -d openoptimize -1 -v ON_ERROR_STOP=1 -q -o /dev/null -c "DROP SCHEMA public CASCADE" -c "CREATE SCHEMA public AUTHORIZATION pg_database_owner" -c "GRANT USAGE ON SCHEMA public TO PUBLIC" -f "$f"; s=$?; rm -f "$f"; exit $s' < openoptimize.dump
```

When the app starts, it updates the restored database to the version you are
running.

Start the app again. `up -d` rebuilds the containers, so a key you changed in
`.env` takes effect:

```bash
docker compose up -d --no-build web worker
```

The other Docker volume holds saved searches and pages and a generated key.
Losing it means everyone signs in again and pages are read again the next
time a brief is built. Share links keep opening, but the **Shared links** screen can't
copy them again; end them and make new ones to send. Webhooks stop sending
until you make them again. If you kept the old install's key (in `.env`, or
read from the old volume), set it in `.env` on the new install before you
start the app, so links, webhooks and connected websites keep working. Without it,
reconnect each website under **Settings → Integrations**. See "The encryption key" below.

Back up your `.env` file whenever you back up the database. It holds
`DJANGO_SECRET_KEY` and `OPENOPTIMIZE_LINK_KEY`, and without them a restore on
a new machine can't use the old share links, webhooks and connected websites. The encryption
key is also what protects share links, webhook secrets and website passwords in the
database file (see "The
encryption key" below), so keep the copy of `.env` somewhere else, with its own
permissions, and not in the folder or off-site place that holds the database
backups.

### Restoring a `pg_dumpall` backup

Many people already back up every Postgres container with `pg_dumpall`, which
writes plain SQL for the whole database server, roles included:

```bash
docker compose exec -T db pg_dumpall -U openoptimize > openoptimize-all.sql
```

You can't load that file into a running install as it is. The database and its
tables already exist, so the file's `CREATE` statements clash and you are left
with errors or duplicates. Drop the database first, then load the file into the
`postgres` database, which the file uses to create `openoptimize` again.

1. Stop the app:

   ```bash
   docker compose stop web worker
   ```

2. Drop the `openoptimize` database:

   ```bash
   docker compose exec -T db psql -U openoptimize -d postgres -c "DROP DATABASE openoptimize WITH (FORCE)"
   ```

3. Load the file:

   ```bash
   docker compose exec -T db psql -U openoptimize -d postgres < openoptimize-all.sql
   ```

   A `role "openoptimize" already exists` error while it loads is expected and
   harmless: the role was already there. Any other error is not, so read the
   output before you go on.

4. Start the app again:

   ```bash
   docker compose up -d --no-build web worker
   ```

The file also restores the database password. The stack's `compose.yaml` uses
the same password on every install, so nothing needs changing. If the old
install had a different password in `compose.yaml`, use that same value on the
new one, or run `ALTER ROLE openoptimize PASSWORD '<new password>'` in
`psql` after step 3.

On a new machine, copy your old `.env` into place and start the stack once
first so the `db` container exists, then use the same steps. If you are unsure
the file is good, take a `pg_dump -Fc` backup first (above): step 2 deletes the
database before step 3 shows whether the file loads.

### A nightly backup

This cron line backs up the database at 2am, writes a file named for the day,
and keeps the last 7. It works from cron because `exec -T` doesn't need a
terminal and `-p` names the project. Add it to the crontab of a user who can
run Docker (`sudo crontab -e` for root), and change `/srv/openoptimize` to the
folder with `compose.yaml`, `openoptimize` after `-p` to your project name
(`docker compose ls` shows it), and the backup folder to one that exists and
has no spaces in its path:

```cron
0 2 * * * umask 077 && cd /srv/openoptimize && f=/var/backups/openoptimize/openoptimize-$(date +\%F).dump && { docker compose -p openoptimize exec -T db pg_dump -U openoptimize -Fc openoptimize > "$f.tmp" && mv "$f.tmp" "$f" || { rm -f "$f.tmp"; false; }; } && ls -1t /var/backups/openoptimize/openoptimize-*.dump | tail -n +8 | xargs -r rm --
```

`umask 077` keeps the files readable by you alone: they hold everyone's emails
and password hashes. A failed dump leaves no file and removes none of the old
ones. If cron can't find `docker`, put its full path (`which docker`) in the
line. Check a backup reads with:

```bash
docker compose -p openoptimize exec -T db pg_restore --list < /var/backups/openoptimize/openoptimize-2026-12-21.dump
```

Run it from the folder with `compose.yaml`. Back up `.env` as well, as above, and copy the backups off the server: this
line keeps them on the same machine as the database.

### The encryption key

Share links, webhook secrets, the passwords of connected websites and Google
connections are kept encrypted in the database, so the ones in a backup can't be read or
used without the encryption key.
This holds for backups made after the update that sealed them. An older backup
holds them readable: share links from before the encryption key update, and webhook
secrets from before the webhook update.
The key that encrypts them is `OPENOPTIMIZE_LINK_KEY` in
`.env`, or `DJANGO_SECRET_KEY` (or the generated key above) when that is not
set. Keep it apart from your database backups. If the key changes, links
still open, but the **Shared links** screen shows **Can't copy** for links made before
the change. Set the old key back to copy them again. Webhooks are harder hit:
one made before the change can't sign its deliveries, so they fail until you
set the old key back or make the webhook again. A delivery that failed in the
meantime is not sent again. A connected website stops working until you set the old
key back or reconnect it under **Settings → Integrations**. Setting `OPENOPTIMIZE_LINK_KEY` for the first time
counts as a change, so give it the key already in use. If you rely on the
generated key, read it with `docker compose exec web cat /data/secret_key` and
put that value in `.env` before you change anything else. Google connections
show **Reconnect** after a change.

### If a backup gets out

The encryption key protects share links, webhook secrets, website passwords and Google
connections only. A backup still
holds every brief, draft and image, everyone's email address, and the session
of everyone who was signed in when it was made. A session works as
that person, **Shared links** included, for up to 30 days. To end every session
at once:

```bash
docker compose exec web python manage.py end_sessions
```

Everyone signs in again with their password. It also ends every password
reset link not yet used, since a session from the backup could have made one
for any account and kept it for later. Make new reset links for anyone who
still needs one. Then end and remake any webhooks
under **Settings → API and webhooks**, so receivers stop trusting the old secrets. This
matters most when the backup was made before webhook secrets were encrypted,
or when the encryption key leaked with it.

End every share link too if any of these is true:

- the backup was made before share links were encrypted;
- the encryption key may have leaked with it, such as a copy of `.env` or the data
  volume beside the database. Changing the key afterward does not help: anyone
  who already read the links keeps them;
- someone may have used a session from it, since a session can copy links
  from the **Shared links** screen.

```bash
docker compose exec web python manage.py end_links
```

Links that were ended open nothing. Make new ones with **Share** on each brief and
send them again.

A session from the backup may have been used before you ended it. If it was an
owner's, it could have left a way back in that outlasts the session. Check:

- **Settings → API and webhooks**: revoke any access token you don't recognize, and any
  webhook you didn't add.
- **Settings → Integrations**: disconnect any website you didn't connect. If the encryption key
  leaked with the backup, also revoke each website's OpenOptimize password in
  WordPress, under **Users → Profile → Application Passwords**, then reconnect it.
- **Settings → People**: remove anyone you don't recognize, and cancel any invite you
  didn't send.
- Anyone who says their password changed without them doing it: make them a
  new reset link. An owner can make a reset link for anyone, so a stolen owner
  session could have taken over another account.

## Update

Back up the database first. If you pinned
`OPENOPTIMIZE_VERSION` in `.env`, update it to the new release (leaving it unset follows `latest`), then pull and
restart:

```bash
docker compose pull --policy always
docker compose up -d --no-build
```

`docker compose up` on its own keeps the image you already have, so run `pull`
first, with `--policy always`: a plain `docker compose pull` skips a version tag
already on this machine, even a local build under that tag. `--no-build` makes a mistyped version fail instead of quietly building
from your checkout.

From 1.5.0, each time it starts, the app writes a line saying which image it
is (see `docker compose logs web`). A published image gives its release number. A local
build that isn't tagged `dev` prints a warning instead. To replace it with the
published image, set `OPENOPTIMIZE_VERSION` to a release in `.env`, and in your
shell if you exported it there (or remove it for `latest`), then run the two
commands above.

If you build from a local checkout instead of using the published image, set
`OPENOPTIMIZE_VERSION=dev` in `.env` so your build is never tagged `latest`,
then:

```bash
git pull
docker compose up --build -d
```

The [README](https://github.com/OpenOptimize/openoptimize#running-a-published-image)
has more detail on pinning versions and rolling back.

Next: [Add your site](sites.md), or go straight to [creating a brief](create-a-brief.md).
