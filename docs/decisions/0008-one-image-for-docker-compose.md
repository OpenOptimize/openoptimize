# 0008: One image, three services, for `docker compose up`

**Status:** accepted (2026-12-12)

## Context

The promise is one command. The app has a web process, a worker that builds
briefs, and Postgres. The server also needs Node, because the score is
re-run there with the same TypeScript the browser runs
([0004](0004-server-rescore-through-node.md)).

## Decision

- **One image** holds Python, the Node binary, the scorer source and the
  built frontend. `web` and `worker` are the same image started with a
  different command. Two images would drift.
- **Dependencies are installed in a build stage** and only the finished
  virtual environment is copied into the image. uv, its download cache, npm
  and the frontend sources stay behind. The build stage and the final stage
  use the same Python base image, because the environment points at that
  interpreter. Tests are left out through `.dockerignore`.
- **Django serves the built frontend** through WhiteNoise. There is no
  separate web server container to configure for a first install.
- **`web` runs the database migrations on start.** `worker` waits until `web`
  is healthy, so it never meets a database without tables.
- **A named volume at `/data`** holds the page and search cache and the
  generated secret key, shared by `web` and `worker`. Postgres has its own
  volume.
- **`.env` is optional** at start-up. Without DataForSEO keys the app runs and
  says plainly that it cannot build a brief yet.
- The container runs as a non-root user.
- The Postgres password in `compose.yaml` is a fixed default. The database is
  not published on a host port, so it is reachable only from the other two
  containers. Anyone exposing it changes the password.

## Consequences

- The image is about 540 MB (it was 800 MB before the dependencies moved to
  a build stage). What is left is the Python environment (about 310 MB,
  mostly Django, numpy, spaCy and its English model), the Node binary (about
  120 MB) and the Debian base. Going further means changing what is
  installed, not how.
- With no version set, `docker compose up` pulls the latest release
  ([0032](0032-compose-defaults.md)); `--build` builds locally. Tagged releases publish the
  image to `ghcr.io/openoptimize/openoptimize`
  ([0015](0015-publishing-the-image.md)).
- Serving over https is left to whatever sits in front (Caddy, a tunnel, a
  load balancer), with three settings to tell Django about it.
