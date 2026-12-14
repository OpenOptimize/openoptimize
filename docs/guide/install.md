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

The first start builds the image, which takes a few minutes. When it is ready,
open `http://localhost:8000`. Your briefs live in a Docker volume and survive
restarts.

To use another port, set `OPENOPTIMIZE_PORT` in `.env`.

## Keys it needs

| Setting | Needed | What it is for |
| --- | --- | --- |
| `DATAFORSEO_LOGIN` and `DATAFORSEO_PASSWORD` | Yes | Search results. Use the API login and API password from your DataForSEO [API access page](https://app.dataforseo.com/api-access), not your account password. |
| `FIRECRAWL_API_KEY` | No | Reading pages that a plain request cannot fetch. OpenOptimize always tries a plain request first. |

Keep `.env` private and never commit it. Without the DataForSEO keys the
**New brief** page says a brief cannot be built yet. Add the keys and restart.

## Create the first account

The first visit asks you to set up the install:

1. Enter your name, email and a password of at least 10 characters.
2. Name your workspace. The default is "My workspace".
3. Choose **Create account**.

That account owns the install. After that, the page asks you to sign in.

## What searches cost

Every brief runs searches on DataForSEO, and DataForSEO charges your account
for each one. A brief costs one search for the main keyword and one for each
extra keyword you add, plus one more when the first results are thin. Reading
the pages themselves costs nothing, unless a page needs Firecrawl.

Every search and every page is saved on disk, so building the same brief again
costs nothing the second time.

The app does not show a running total yet. To see what has been spent, run
this while OpenOptimize is up:

```bash
docker compose exec web python -m engine --spend
```

It prints the total per provider from the saved tally. Your provider's own
dashboard is the authority on what you are billed.

## Running it on a server

Behind https, a few more settings are needed: the allowed hostnames, trusted
origins and secure cookies. They are explained in comments in `.env.example`.

## Update

```bash
git pull
docker compose up --build
```

Tagged releases also publish an image you can pull instead of building. The
[README](https://github.com/OpenOptimize/openoptimize#running-a-published-image)
has the steps.

Next: [Create a brief](create-a-brief.md).
