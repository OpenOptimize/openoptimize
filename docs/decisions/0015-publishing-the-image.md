# 0015: Tagged releases publish the image to ghcr.io

**Status:** accepted (2026-12-14)

## Context

The first `docker compose up` builds the image, which takes a few minutes and
needs the whole repository. A published image lets an install pull instead.
Publishing needs rules for when it happens, what the tags mean and what the
workflow is allowed to do.

## Decision

- **Pushing a version tag publishes.** A tag of the form `v1.2.3` builds and
  pushes `ghcr.io/openoptimize/openoptimize:1.2.3`. Nothing else publishes:
  not a merge to `main`, not a pull request.
- **`latest` follows full releases only.** A pre-release tag such as
  `v1.2.3-rc.1` gets its own image tag and leaves `latest` alone.
- **amd64 and arm64 in one image name.** Both are built on one runner, the
  second under emulation. The slow steps (dependency downloads and the
  frontend build) are few, so one simple job is preferred over one runner per
  architecture and a merge step.
- **The workflow token is the only credential.** The publishing job has
  `packages: write` and `contents: read`; every other job is read-only.
  Actions are pinned to commit SHAs, with the version in a comment.
- **Pull requests that touch the image build it for both architectures and
  push nothing**, so a broken Dockerfile is caught before a release.
- **`compose.yaml` stays one file.** `OPENOPTIMIZE_VERSION` picks the image
  tag; originally unset defaulted to `dev`, the locally built image
  ([decision 0029](0029-compose-defaults.md) changes the unset default to
  `latest` with `pull_policy: missing`).

## Consequences

- Cutting a release is pushing a tag. Whoever pushes the tag publishes.
- Published tags are not rebuilt. A fix is a new version.
- If the emulated build becomes slow, move to one native runner per
  architecture and keep the same tags.
- The first publish creates the package on ghcr.io. Its visibility is set
  once by hand in the organisation's package settings.
