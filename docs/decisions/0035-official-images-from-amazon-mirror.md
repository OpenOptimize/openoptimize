# 0035: Pull official base images from Amazon's public mirror

**Status:** accepted (2026-12-17)

## Context

CI, `compose.yaml`, the dev container, `scripts/setup.sh` and the
`Dockerfile` pulled the official `postgres`, `node` and `python` images from
Docker Hub without logging in. Docker Hub limits anonymous pulls by address,
and GitHub's runners share addresses, so CI failed for everyone whenever the
shared allowance ran out. A Docker Hub login fixes only builds that can read
repository secrets, which excludes pull requests from forks.

## Decision

- Pull the official images from `public.ecr.aws/docker/library/`, Amazon's
  public copy of Docker Hub's official images. The images and tags are the
  same; only the address changes.
- Use the same address everywhere a Docker Hub official image is pulled, so
  CI tests what self-hosters run.
- `cloudflare/cloudflared` stays on Docker Hub. It is not an official image,
  is pulled only with the optional `tunnel` profile, and CI does not start it.

## Consequences

- No account or secret is needed, and fork pull requests build the same way.
- Self-hosted installs download Postgres once more under the new address on
  their next `docker compose pull`. The database volume is unchanged.
- If the mirror is unavailable, switching back is a one-line change per file.
