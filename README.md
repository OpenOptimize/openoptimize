# OpenOptimize

An open-source SEO content editor with a score you can see inside.

Enter a keyword and OpenOptimize reads the pages that rank for it, builds a
brief of the terms and structure they share, and scores your draft out of 100
as you write. Click the score or any term to see which pages use it, how
often, how much it weighs and what range you are aiming for. The same draft
always gets the same score.

> **Status: pre-release.** The first release is being built in the open. Follow
> the [milestones](https://github.com/OpenOptimize/openoptimize/milestones) to
> see what is planned and what has landed.

## What the first release covers

- **Briefs**: keyword in, brief out in a couple of minutes.
- **Editor**: write against a live score, with next actions and term targets.
- **Shared writer links**: send a writer a link that needs no account.
- **Scoring explorer**: every number and term explained, with its evidence.
- **Export**: take the draft out as Markdown or HTML.

## How the score works

The method is written down in [`docs/methodology`](docs/methodology), with
sources, and the code that computes it is in
[`packages/scorer`](packages/scorer). There is one implementation of the
score. It runs in your browser while you type and again on the server when a
draft is saved.

The score is feedback on coverage, not a prediction of rankings.

## Bring your own data keys

OpenOptimize uses [DataForSEO](https://dataforseo.com) for search results, and
optionally [Firecrawl](https://firecrawl.dev) for pages that cannot be read
with a plain request. You supply your own keys; see `.env.example`.

## Licence

MIT, except the [`ee/`](ee) directory, which is reserved for commercially
licensed features and is currently empty. See [LICENSE](LICENSE).

## Contributing

Issues and pull requests are welcome. Start with
[CONTRIBUTING.md](CONTRIBUTING.md). Security problems go through the private
process in [SECURITY.md](SECURITY.md).
