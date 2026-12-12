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
licences). No GPL, AGPL or share-alike dependencies.

## Getting set up

See the [README](README.md#development) for running the stack and the tests.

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
