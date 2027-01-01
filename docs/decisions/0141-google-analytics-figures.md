# 0141: Google Analytics figures, day by day

**Status:** accepted (2026-12-31). Builds on [0140](0140-several-google-accounts.md) for the accounts and [0071](0071-search-console-figures.md) for the way an import runs.

## Context

Search Console says how people find a page, and nothing about what they do next.
Google Analytics knows that: visits, engagement, key events and revenue. A site
should be able to show the two side by side. The two count different things, so
they must never be mixed up or added together.

Google gives Analytics figures as reports, asked for one at a time. Several
things about them shape what can be kept:

- A report gives at most 250,000 rows, and each asks for a share of an allowance
  that is counted per property, per day and per hour
  ([quotas](https://developers.google.com/analytics/devguides/reporting/data/v1/quotas)).
- Figures go on changing: it can take 24 to 48 hours to count a day, some visits
  arrive up to 7 days late, and Google can take 12 days to say which visit a key
  event belongs to
  ([data freshness](https://support.google.com/analytics/answer/11198161)).
- People can't be added up. One person on two days is one person over both, and
  Google only knows that for the dates it was asked about.
- Google can estimate from a sample, hold back small numbers, or put the
  smallest rows together as `(other)`. It says so in each answer
  ([what to expect](https://developers.google.com/analytics/devguides/reporting/data/v1/reporting-data-expectations)).
- An account can be allowed to read a property and not its revenue. Google then
  still answers, and only says apart from the figures that revenue is restricted.

## Decision

**One request for each kind of figures for each day.** There are nine kinds: the
day's totals, totals by host, landing pages, landing pages by channel, by source
and medium, by country and by device, pages viewed, and key events by landing
page. Each is stored whole in one go, so stopping never loses a finished day. A
new kind can be added later and only that is fetched.

**The newest day first, back to the first one Google has.** One small request
first asks which days have anything at all. The days between that have nothing
are stored as nothing, without asking for each, unless Google says it held
something back. A missing day from the last
three may only not be counted yet, so it stays unknown.

**A day is read again until it is 12 days old**, and then left alone. A day that
wasn't read after that, because no import ran, is read one last time.

**Far less than before is not believed at once.** If a new answer comes to less
than half of what is held, what is held stays, until Google has said so three
times in a row. It never replaces what Google gave after the 12 days. A smaller
drop is taken at once, as Google corrects key events downward too.

**Unknown is never 0.** When the account can't see revenue, the day's revenue is
stored as unknown. An amount already known is kept, with the visits it came with, once
Google had finished counting the day. A total that includes such a day is unknown too. Once an
account that can see it is connected, the import prefers that account and reads
those days again. How many days are sampled, held back or rolled up is kept for
each kind, and shown.

**A site counts the visits that began on its own pages**, by the same rules as
everywhere else here (its hosts and paths). A property for several sites is
imported once and cut down for each. When two properties count one website, each
of its days comes from the one with more visits, so none is counted twice. Without
visits by host to compare, it comes from the first that has any.

**A page is the address without its query**, as Google gives landing pages. It is
matched to the site's own pages. What Google writes for a page it can't name,
`(not set)` and `(other)`, is kept and counted apart.

**Half of the allowance is left for others.** While filling in the past, an
import stops once half of the property's hour or day is used, and goes on when
Google renews it. Other tools reading the same property keep working. Days that
can still change don't wait for that.

**One kind that fails never stops the rest.** A kind Google refuses is left out
for a month. When it doesn't answer for a kind, the import asks for one small
figure of the same day: if that is answered, the kind was too much, and is left
out for a day. **Import** asks for both again.
If Google refuses the daily totals, or answers nothing at all, the import stops
and says why.

**Choosing a property starts its import**, as there is nothing to decide first.
Google Analytics imports take turns with Search Console imports, and give way to
one somebody is waiting for.

**Taking a property off a site keeps what was imported.**

## Size

Measured on made-up days of a property with 5,000 pages, 3,000 of which begin a
visit each day: about 35,000 rows and 7.7 MB a day. Three years of that is about
38 million rows and 8.4 GB, of which 1 GB is so that one page can be read, or a
property deleted, without going through every figure. Storing a day took 2 to 12
seconds, by how busy the computer was; asking Google takes far longer, and depends
on its allowance. A small site needs far less.

One kind of one day is held in memory while it is stored. A day with 250,000 rows
of one kind, which only a very large site has, needs about 1 GB for a moment.

## What only a real property can show

Everything here was built from Google's reference and tested against made-up
answers. Nobody has yet seen:

- that Google accepts every one of these combinations, above all host with
  landing page, and ten figures in one request;
- what one day costs of the allowance, and so how long a long history takes;
- how far landing pages split by source or country add up to less than the day's
  total.

## Consequences

- People over a range can't be shown, only people for a day, and new people.
- Google's own screens can show slightly different numbers: they may use other
  rules for `(other)` and sampling.
- The figures are a day in the property's own time zone. Search Console's days
  are in California's, so the same date is not quite the same hours in both.
