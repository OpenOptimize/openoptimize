# 0088: CI asks Docker Hub when Amazon refuses an image

**Status:** accepted (2026-12-27). Adds to
[0035](0035-official-images-from-amazon-mirror.md) and
[0076](0076-backend-tests-in-parts.md).

## Context

"Docker Compose starts" failed now and then because Amazon's registry refused an
image with "Data limit exceeded" (issue #410). The backend jobs already ask Docker
Hub when that happens (decision 0076). This job gets its images through
`compose.yaml` and the `Dockerfile`, which name Amazon and are what self-hosters run.

## Decision

- **The job downloads the official images first.** It reads their names from
  `compose.yaml` and the `Dockerfile`, so a new one is covered without a second list.
- **Amazon first, then Docker Hub.** An image from Docker Hub is given Amazon's name.
  Compose and the build then use it, even while Amazon is still refusing.
- **Neither file changes.** Self-hosters still download from Amazon.

## Consequences

- The job still fails when both registries refuse, or when the app does not start.
- The build still asks Amazon whether it has a newer copy. If Amazon answers that
  but then refuses the download, and its copy differs from Docker Hub's, the job can
  still fail.
- The `uv` image comes from GitHub's registry and has no fallback.
