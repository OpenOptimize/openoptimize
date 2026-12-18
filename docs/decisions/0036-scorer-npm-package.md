# 0036: Publish the scorer to npm, use its source inside the repository

**Status:** accepted (2026-12-17)

## Context

The website demo, and anyone else, should run the real score, so
`@openoptimize/scorer` is published to npm (issue #149). npm needs built
JavaScript and type declarations in `dist/`. Inside the repository the
frontend, the Google Docs add-on and the backend used the TypeScript source
directly. Pointing them at `dist/` would mean a build after every `npm ci` and
after every change to the scorer, or the type check, the tests, the Docker
image and the dev server fail or score with stale code.

## Decision

- `packages/scorer/package.json` describes the published package: `exports`
  and `types` point at `dist/`, and only `dist/` and the README ship.
- The frontend and the Google Docs add-on resolve `@openoptimize/scorer` to
  `packages/scorer/src/index.ts` through an alias in `vite.config.ts` and a
  matching `paths` entry in `tsconfig.json`.
- The backend and the Docker image keep running `src/cli.ts` with Node.
- The scorer's `typecheck` script also runs the package build, so CI proves
  the published build compiles.
- A `scorer-v<version>` tag stages a release; it goes live only when a
  maintainer approves it with their own second factor. The workflow fails if
  the tag does not match `package.json`, and a test ties `package.json` to
  `SCORER_VERSION`.
- The workflow signs in to npm with trusted publishing. The package's trusted
  publisher on npmjs.com allows `npm stage publish` only, with direct
  `npm publish` left off, so a compromised workflow run cannot put a version
  live by itself.
- Only the job that stages the tarball can request an npm sign-in. Installing,
  testing and packing run in an earlier job without that permission.

## Consequences

- `npm run setup`, the dev servers and the Docker image need no extra build
  step, and a scorer change shows up at once everywhere in the repository.
- A new workspace that imports the scorer needs the same alias and `paths`
  entry, or a build of the scorer first.
- The published package is checked by `npm publish --dry-run` on pull requests
  that touch the scorer.
