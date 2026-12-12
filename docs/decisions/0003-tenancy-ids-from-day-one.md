# 3. Organisation and workspace IDs from day one

Status: accepted, 2026-12-12

## Context

The first release has one workspace. Later editions add several workspaces
per organisation. Adding a tenant key to every table after the fact means a
risky migration and a review of every query.

## Decision

Every tenant-owned row carries a `workspace` foreign key, and every workspace
belongs to an `organisation`. The first release creates exactly one of each on
first run and offers no way to create more. All queries go through the
workspace, never around it.

## Consequences

Multi-workspace becomes a feature to switch on, not a migration. The first
release carries two tables and a foreign key it does not strictly need.
