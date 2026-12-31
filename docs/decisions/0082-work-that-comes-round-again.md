# 0082: Work that comes round again is a row with a due time, and Search Console imports use it

**Status:** accepted (2026-12-26). Refs #384. Builds on
[0005](0005-background-jobs-in-postgres.md), [0070](0070-google-connection.md),
[0071](0071-search-console-figures.md) and
[0081](0081-everything-search-console-has.md).

## Context

Google drops each day of Search Console figures after 16 months, and an import only
ran when someone pressed a button. Forgetting loses history for good. Rank tracking
and content refresh will need regular work too.

0005 said to come back to this when scheduling was needed, and to prefer Django's
tasks framework if its database backend had settled. On 26 December 2026 it hasn't:

- Django 6.0 and 6.1 include the framework, but only with backends for
  development and testing.
- The database backend is a separate package, `django-tasks-db`. It is at 0.13 and
  marked beta. It has no recurring work, no retries, and no recovery of
  work lost with its worker. We would write all three ourselves and also move every
  job we have.

## Decision

### The scheduler

- **We keep our own worker and add one table.** `Schedule` has a workspace, a kind
  of job, what it's about, a switch and when it is next due. `schedules.tick`
  queues an ordinary `Job` for each row that is due. How often each kind comes round
  is set in code (`schedules.EVERY`).
- **The tick is housekeeping**, which the worker already does every five minutes. So a
  turn can start a few minutes late, or later while the main thread builds a brief.
  Fine for work done a few times a day.
- **Several workers are safe.** Each row is locked, moved to its next turn and
  has its job queued in one transaction. A row another worker holds is skipped. A
  crash leaves both done or neither.
- **After downtime it catches up once.** The next turn is worked out from now,
  in step with the old ones, so a week off queues one job. If the last turn's job is
  still waiting, the new turn adds nothing. If a worker takes that job up just before the
  scheduler first looks, there are two, and the second finds little left to do.
- **Start times are spread** over the whole round, by a hash of what the row is about.
- **The scheduler only says when.** The job's handler decides whether to do
  anything, so nothing here knows about Search Console.

### Automatic imports

- **Every six hours, each property looks for new days.** Google makes days final at no
  fixed time, and may not finish every search type and scope together. So nothing assumes
  a delay. Each look asks, for each source, which days are final. That is
  one request without pages or searches, the lightest there is. The heavy requests are only
  for days not held yet. A look that finds none ends there and joins nothing to pages.
  So a join that failed is tried again an hour later.
- **On from the first import**, for each property. An upgrade turns it on for
  properties already imported.
- **The switch is the property's, not the site's.** A property is imported once
  however many sites use it, so sites that share one can't differ. Changing it in
  one site changes it in all of them, and the window says so.
- **It goes back as far as anyone has asked by hand**, up to 16 months. Someone who
  chose 3 months keeps every day since then, and doesn't get the 13 before. Each run
  asks Google which days it has and fetches those missing, so gaps fill themselves.
- **Never two imports of one property.** An automatic one doesn't start while one is
  under way. Pressing **Import** takes over from an automatic one, which stops at its next
  request to Google and writes nothing more.
- **It gives way.** Imports run on the thread kept for long jobs, so a brief build
  never waits. An automatic import also hands over, between requests for one kind of a day
  and the next, to an import someone started, a site being read or a property being
  deleted, and looks again a minute later. With `WORKER_SITE_THREADS` above 1, an import someone
  started can run beside an automatic one, and both draw on Google's quota.
- **A kind Google keeps refusing stays left alone** (0081). Pressing **Import** asks
  for it again at once, and so does connecting Google anew: what one account was
  refused says nothing about another.
- **Stopping one ends that one.** The next one still runs. Turning the switch off
  ends an automatic import under way too, but not one started by hand.

### Whose authority it has

- **The workspace's, not a person's.** An owner or admin started the first import or
  turned the switch on, for the workspace. What lets it read is the Google
  connection, which belongs to the workspace or organization and also outlives whoever
  made it (0070).
- **So it carries on when that person leaves or is demoted.** Any owner or admin can
  see it, turn it off, take the property off or disconnect Google, and each of those
  ends it, part way through too. An import someone started by hand still stops when they
  lose their role, as 0071 says, and the next automatic one picks up what is left.
- **One job reads through one connection.** If Google is connected again part way through,
  the job ends and one with the new connection follows at once. So no day mixes two
  accounts, and nothing one account was refused is held against the other.
- We didn't tie it to the person. It would stop when they left, with only a
  warning on a screen that may not be opened for months, and history would be lost.

### When it doesn't work

- **Settings → Sites says so on the site's own row**, not only in the window: Google
  disconnected, the connection withdrawn, access to a property lost, any other failed import,
  or none finished for three days. What stopped the last one is said until Google answers again. Each says what to do, when one last finished and when
  the next is due. The three days are counted when the page is read, so they show even
  if no worker is running.
- A first import can take days. While it still brings figures in, it isn't called
  late.
- **A late day isn't a failure.** Nothing is said until Google's newest final day is more
  than 10 days old, and only for a property with figures on at least 20 of the 28 days
  before it. Then the message says imports work and Google is behind.
- **A failed one is tried again at the next look**, so what is put right at Google needs
  nothing more here.

## Consequences

- Nothing sends an email or message. Someone has to open Settings → Sites. Google
  keeps 16 months, so there is a long time to notice.
- A property whose switch is off has no warning about being out of date.
- A Google client in testing mode ends each connection after 7 days (0070), so its
  imports stop weekly until someone reconnects.
- Each look asks ten questions, so forty a day for each property, and up to about 65 more
  for each new day.
