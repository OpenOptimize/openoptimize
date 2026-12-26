# Contributing to OpenOptimize

Thanks for taking a look. OpenOptimize is small and young, so a short
conversation before a large change saves everyone time.

## Ways to help

- **Report a bug** or a brief that looks wrong, using the issue templates. For
  a bad brief, the keyword, country and what looked wrong is the most useful
  thing you can send.
- **Suggest a feature** in an issue before building it. The first release is
  deliberately narrow, and later tools are planned separately.
- **Send a pull request** for an open issue. Comment on the issue first so two
  people do not do the same work.

## How work flows

1. Every change starts from an issue. Milestones show what is planned.
2. Branch from `main`. Name the branch after the issue, for example
   `42-term-variants`.
3. Keep pull requests small and about one thing. Reference the issue with
   `Closes #42` in the description.
4. CI must pass. Add or update tests for behaviour you change.
5. A maintainer reviews and squash-merges.

### Working with a coding agent

Coding agents are welcome, whichever tool you use. [`AGENTS.md`](AGENTS.md)
holds the conventions they follow, and issues labelled `agent-ready` are
written so an agent can pick them up from the issue alone. The same rules
apply as for anyone else: one issue, a small pull request, signed-off commits,
CI passing, and an account of what was and was not checked. You are
responsible for what your agent submits.

Choices a contributor would otherwise have to guess at are written down as
short decision records in [`docs/decisions`](docs/decisions). If your change
makes or reverses one, add a record in the same pull request.

## Sign your commits (DCO)

OpenOptimize uses the [Developer Certificate of Origin](https://developercertificate.org/)
instead of a contributor licence agreement. Signing off says you wrote the
change, or otherwise have the right to submit it under the project's licence.

Add a sign-off line to every commit with `-s`:

```bash
git commit -s -m "Explain what changed"
```

This adds `Signed-off-by: Your Name <you@example.com>`. CI checks for it.

## Licensing

Code outside `ee/` is MIT licensed, and contributions to it are accepted under
MIT. Do not add a dependency, font or icon set unless its licence is
compatible with MIT (MIT, BSD, Apache-2.0, ISC and similar permissive
licences). No GPL or AGPL dependencies. A library under LGPL or MPL-2.0 is
allowed only when it is used unmodified as its own installed package, and the
pull request that adds it says so: see
[decision 0026](docs/decisions/0026-weak-copyleft-libraries.md).

## Getting set up

To try the app, `docker compose up` is enough (see the
[README](README.md#quick-start)). To work on it you need Python 3.13 with
[uv](https://docs.astral.sh/uv/), Node 22.18 or later, and either Docker or a
Postgres 17 database of your own.

```bash
npm run setup
```

This installs the JavaScript and Python packages, starts a development
database in Docker if one is not already running, and creates its tables. To
use your own database, set `DATABASE_URL` first. It is safe to run again.

Then, each in its own terminal:

```bash
source scripts/env.sh
(cd backend && uv run python manage.py runserver 8000)   # the API
(cd backend && uv run python manage.py runworker)        # builds briefs, imports pages
npm run dev --workspace @openoptimize/frontend           # the app, on :5173
```

Open <http://localhost:5173>. Keys go in `.env` at the top of the repository.

Before you push:

```bash
npm run check
```

It runs what CI runs: types, tests and a build for the scorer and the
frontend, the browser layout tests, then lint, format, migration and test
checks for the backend, and last a few browser tests against the real backend
([decision 0062](docs/decisions/0062-browser-tests-against-the-backend.md)).
Those make a fresh database of their own beside yours, named after it with
`_e2e_` and the checkout on the end, so they never touch your data. The backend
tests also use a database named after the checkout, so two checkouts can run
their checks at once; one checkout can only run them once at a time. A backend
test that takes over two minutes fails with a traceback. CI shares the backend
tests between four jobs; `uv run pytest --part=2/4` in `backend/` runs what the
second one does
([decision 0076](docs/decisions/0076-backend-tests-in-parts.md)). The layout
tests run the app in headless Chromium,
which `npm run setup` downloads (see
[decision 0045](docs/decisions/0045-browser-layout-tests.md)). On Linux
outside the dev container, Chromium also needs some system libraries.
Install them once:

```bash
sudo env "PATH=$PATH" npm exec --workspace @openoptimize/frontend -- playwright install-deps chromium-headless-shell
```

CI also runs the focus-mode tests in WebKit. To run them here, install it and
its libraries, then set `E2E_WEBKIT=1`:

```bash
npm exec --workspace @openoptimize/frontend -- playwright install webkit
```

```bash
sudo env "PATH=$PATH" npm exec --workspace @openoptimize/frontend -- playwright install-deps webkit
```

```bash
E2E_WEBKIT=1 npm run test:browser --workspace @openoptimize/frontend
```

Search results and fetched pages are cached under `.cache/`, so building the
same brief twice costs nothing the second time.

### Working without search keys

Building a brief from a keyword needs DataForSEO keys and costs money. To see
the editor, the score and the scoring explorer without them, create the first
account in the app and then add the sample brief:

```bash
(cd backend && DJANGO_DEBUG=1 uv run python manage.py sample)
```

On a fresh database, add `--with-account` to create the first account and
the sample brief in one step. Sign in with the email printed by the command
and the password from the file it names under `.cache/`.

It is built by the real brief builder from invented pages kept in
`backend/briefs/sample.py`, with a half-written draft. It makes no network
calls. The tests never need keys either.

## Scorer npm releases

`@openoptimize/scorer` is released to npm in two steps. First a maintainer
pushes a tag of the form `scorer-v` followed by the scorer version, for example
`scorer-v0.4.0`, and a GitHub Actions workflow stages that version on npm.
Then a maintainer of the `@openoptimize` npm organisation approves the staged
version, on the package's page on npmjs.com or with
`npm stage approve <stage-id>`, and only then does it go live.

The tag must match `SCORER_VERSION` in `packages/scorer/src/score.ts` and the
`version` field in `packages/scorer/package.json`. An app release leaves that
version alone: it changes only when the score does.

The workflow tests and packs the package in a job that cannot sign in to npm,
then stages that tarball from a separate job through trusted publishing, so no
npm token is stored anywhere. On npmjs.com the package's trusted publisher is
this repository's `scorer.yml`, allowed `npm stage publish` only, with direct
`npm publish` left off. Nothing is staged from a pull request; those runs only
execute `npm publish --dry-run`.

## Scoring changes

The score is the product. A change to how terms are chosen or how a draft is
scored must:

- keep the score deterministic (the same draft and brief always give the same
  number);
- keep one implementation of the score, in `packages/scorer`;
- bump the scorer or brief-builder version;
- update [`docs/methodology`](docs/methodology) so the written method matches
  the code.

## Conduct

Everyone taking part is expected to follow the
[code of conduct](CODE_OF_CONDUCT.md).
