# 0026: LGPL and MPL libraries are allowed when used unmodified

**Status:** accepted (2026-12-16)

## Context

The rule was that every dependency must be MIT-compatible, with no GPL, AGPL
or share-alike material. The security review before 1.0 (issue #64) read the
licence of everything that ships and found three packages that are neither
permissive nor GPL:

| Package | Licence | Used for |
|---|---|---|
| psycopg, psycopg-binary | LGPL-3.0 | The Postgres driver Django uses |
| certifi | MPL-2.0 | The list of trusted certificate authorities |
| tqdm | MPL-2.0 | Pulled in by spaCy |

The user guide's build tool also pulls in `@img/sharp-libvips` (LGPL-3.0 or
later). It runs only when the guide is built and is not part of the product.

Django has no supported Postgres driver under a permissive licence, and
Postgres is the project's only datastore. The rule as written did not say
whether these were allowed.

## Decision

A library under LGPL or MPL-2.0 may be a dependency when all of these hold:

- It is used as published, unmodified.
- It is installed as its own package from its usual registry, not copied into
  this repository.
- Nothing from it is pasted into OpenOptimize's own files.

GPL and AGPL stay out, as does any other licence that would put terms on
OpenOptimize's own code. Fonts and icon sets are unchanged: permissive
licences and OFL only.

Check the licence before adding anything, as before. A new LGPL or MPL
dependency is named in the pull request that adds it.

## Consequences

- OpenOptimize's own code stays MIT. Both licences apply to the library's own
  files, not to a program that uses the library.
- Nobody may patch one of these libraries inside this repository. A fix goes
  to the library's own project, or the library is replaced.
- Someone who redistributes an install passes on these libraries under their
  own licences, which the packages carry with them.
- The four packages above are the whole list today. This record is not a
  licence audit of future dependencies and is not legal advice.
