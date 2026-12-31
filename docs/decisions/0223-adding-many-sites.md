# 0223: Adding many sites at once

**Status:** accepted (2026-12-31). Follows [0096](0096-adding-a-site.md).

## Context

Someone with twenty properties in Search Console had to add twenty sites one by one. Each also started its import at once, and twenty imports of 16
months queue up for a long time.

## Decision

- **It is a second view of Add a site,** offered when two or more properties have no site. Properties that already have one are not listed.
- **Google is asked about each chosen property,** four at a time: its address, main country and country folders, as for one (0096). Everything can be changed before
  anything is made.
- **Country folders are one site unless someone ticks otherwise.** When adding one site the folders are offered first. Among many, a surprise of five sites
  from one property is worse than having to tick a box.
- **The same address is never made twice.** A domain and an address of the same website are two properties. The first listed is used and the other is left out, and
  says so. Leaving the first out brings the other in. A country folder counts too, as it can be a property of its own.
- **Importing is asked, with nothing chosen beforehand.** `import_figures` on `POST /new-sites` is on when left out, so what used it before is unchanged. When off, the
  site has its property and nothing comes in, not even new days, until someone presses **Import** in Settings → Sites.
- **Each property is added by its own request.** One that fails says why on its own row, and the others stay. All or nothing still holds within one property.

## Consequences

- Closing the browser halfway leaves the sites added so far. The list then offers only the rest.
