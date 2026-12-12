# 1. MIT core, a reserved commercial folder, DCO sign-off

Status: accepted, 2026-12-12

## Context

OpenOptimize is meant to be self-hosted freely and also offered as a paid
hosted service. Contributors need to know what licence their work lands under,
and users need to know nothing in the core can be pulled behind a paywall.

## Decision

- Everything outside `ee/` is MIT licensed.
- `ee/` is reserved for commercially licensed features (team management, SSO,
  multi-workspace and similar). Core code never imports from it, and the core
  must build and run with `ee/` deleted.
- Contributions are accepted under the Developer Certificate of Origin: every
  commit carries a `Signed-off-by` line, checked in CI. There is no CLA.
- Dependencies, fonts and icon sets must have a licence compatible with MIT.
  No GPL, AGPL or share-alike material.

## Consequences

Anyone may host OpenOptimize commercially; the hosted edition competes on
service, not on licence terms. Without a CLA the project cannot relicense
contributed core code, which is intended.
