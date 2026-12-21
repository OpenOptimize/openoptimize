# 0032: Compose defaults to the latest published image; new installs listen on localhost

**Status:** accepted (2026-12-16)

## Context

Decision 0015 left `OPENOPTIMIZE_VERSION` defaulting to `dev`, a locally built
image tag. Once tagged releases are published to
`ghcr.io/openoptimize/openoptimize`, that default trips up installs in two ways:

- On a fresh checkout, `docker compose up` spends minutes building the image
  locally instead of pulling the published release.
- Once a local `dev` image exists, later `docker compose up` runs silently keep
  using that stale local image even after `git pull`, and `docker compose pull`
  fails because `dev` is never published.

At the same time, `compose.yaml` published port 8000 on every network interface
(`0.0.0.0`). On a laptop or server without a firewall, a fresh install —
including first-owner setup — was immediately reachable from other machines on
the network before a tunnel or reverse proxy was put in front.

## Decision

- **Default `OPENOPTIMIZE_VERSION` to `latest`, with `pull_policy: missing` on
  `web` and `worker`.** We considered making `OPENOPTIMIZE_VERSION` mandatory
  so compose would refuse to start when unset (`${OPENOPTIMIZE_VERSION:?...}`),
  which makes the version choice explicit. That breaks the one-command start
  promise (`docker compose up` with `.env` optional, decision 0008), as well as
  `docker compose config` and CI's compose check. Defaulting to `latest` —
  which decision 0015 updates only for full releases, never pre-releases — lets
  `docker compose up` pull the latest published release straight away and
  ignores any stale local `dev` image. Setting `pull_policy: missing` alongside
  `build: .` on both `web` and `worker` means `docker compose up` pulls when
  the image is absent, while `docker compose up --build` still builds from the
  local checkout without pulling from ghcr.io first.
- **New installs bind the web port to `127.0.0.1`; existing installs keep
  theirs.** `compose.yaml` publishes
  `${OPENOPTIMIZE_BIND:+${OPENOPTIMIZE_BIND:-}:}${OPENOPTIMIZE_PORT:-8000}:8000`,
  and `.env.example` sets `OPENOPTIMIZE_BIND=127.0.0.1`. A new install copies
  that line; an install whose `.env` predates it keeps listening on every
  interface, as in 1.0 (an empty `OPENOPTIMIZE_BIND=` does the same), so
  nobody's proxy breaks on upgrade and the change does not need a major
  version. Local browser access (`http://localhost:8000`), a reverse proxy on the same host
  (`http://127.0.0.1:8000`), and the `tunnel` profile (`cloudflared` connecting
  to `http://web:8000` over Docker's internal network) all keep working without
  changes. Installs that need direct access from another machine set
  `OPENOPTIMIZE_BIND=0.0.0.0` (or a specific interface address) in `.env`.

## Consequences

- A first `docker compose up` pulls a published release in seconds instead of
  building locally, and `docker compose pull && docker compose up -d` upgrades
  an install without needing to set `OPENOPTIMIZE_VERSION` first.
- Installs that want controlled upgrades pin `OPENOPTIMIZE_VERSION` in `.env`
  (for example `1.0.0`). Without pinning, `docker compose pull` moves to the
  latest full release; a plain restart keeps the image already pulled.
- Contributors testing local changes in Docker pass `--build`
  (`docker compose up --build`, optionally with `OPENOPTIMIZE_VERSION=dev` so a
  local build does not overwrite the local `latest` tag).
- A fresh install made from `.env.example` is not reachable from other machines
  on the network, protecting first-owner setup until a tunnel, reverse proxy or
  explicit `OPENOPTIMIZE_BIND` is set.
- A local build can still end up tagged `latest` (built with `--build` and no
  `OPENOPTIMIZE_VERSION=dev`), and a later plain `docker compose up` runs it.
  So that never happens without a word, published images carry their release
  number (`OPENOPTIMIZE_RELEASE`, a build argument set by `image.yml`), compose
  passes the tag it started (`OPENOPTIMIZE_IMAGE_TAG`), and `web` and `worker`
  say at start-up which image they are: the release, a `dev` build, or a
  warning naming the local build and how to get the published image
  (2026-12-21, #129).
- With `pull_policy: missing`, a plain `docker compose pull` skips a version
  tag already on the machine (Compose still re-pulls `latest`), so a local
  build tagged, say, `1.4.0` was never replaced by the release. Every pull in
  the install and upgrade steps and in the warning is now
  `docker compose pull --policy always`
  (2026-12-21, #129).
- Updates the unset `OPENOPTIMIZE_VERSION` default in
  [decision 0015](0015-publishing-the-image.md).
