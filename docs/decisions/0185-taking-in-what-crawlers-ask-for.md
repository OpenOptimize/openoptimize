# 0185: Crawler requests come from the server, and only crawlers' are kept

**Status:** accepted (2026-12-31, issue #517). Follows [0040](0040-export-and-delete-a-workspace.md).

## Context

Which search engines and AI tools read a site, and what they get, can't be seen from a script on the page: most crawlers never run it. The server
knows, and so does whatever sits in front of it. Their logs also hold every visit by a person, with an IP address, and grow with the site's traffic.
Postgres is the only datastore.

## Decision

**Getting in**

- **Each site has its own address and secret:** `POST /api/crawler-logs/<id>` with `Authorization: Bearer …`. A secret in the address would end up in access logs. The site and
  workspace come from the row that holds the secret and never from what is sent, so one site's secret can't write to another. A wrong address and a wrong secret get the same answer.
- **The secret can be shown again,** so the setup screen can give it filled in. It is sealed with the link key, as webhook secrets are, and looked up by its hash. Replacing it ends the old one at once.
- **A batch is one request on each line, gzipped or not,** as JSON or as Apache and Nginx write their combined format. A batch is taken whole or not at all. A file added by hand goes
  through the same reader. JSON is read by the names Nginx and [Cloudflare](https://developers.cloudflare.com/logs/logpush/logpush-job/datasets/zone/http_requests/) use, so
  Cloudflare can send its logs here itself. It first [tries an address out](https://developers.cloudflare.com/logs/logpush/logpush-job/enable-destinations/http/) with a line that isn't a request, which counts as unreadable and is accepted.
- **A file is read as it arrives and never written to the disk.** Bytes sent, bytes unpacked, lines and the length of a line all have a limit. It is read no faster than the worker counts. If it breaks off, what came is kept.
  One file at a time for each site, as each holds a web thread until it is read.

**What is kept**

- **People are dropped in the request that brings them,** before anything is stored. A crawler is known by the name it gives, from a list kept as data (`crawlers/data/known.json`), or by calling itself a bot.
  The names of SEO crawlers are in it because that is what they send. They are data, not a comparison with anyone.
- **IP addresses and user agents are not stored.** This part doesn't use the IP address at all. Checking a crawler by it is 0186.
- **A query keeps its names and not its values,** unless the site lists that very address as a page. Values are where email addresses and sign-in codes are. A part with nothing after its `=`, or none, is taken for a value.
  The whole query waits with the request until it is counted, normally within a minute, as only then is the site's own list looked at.
- **Only addresses the site covers,** plus `robots.txt` on its hosts, with or without `www`. The rest are counted in the answer and dropped.
- **Cloudflare's lines for its own requests are dropped.** A site with a Worker has [two for each request](https://developers.cloudflare.com/logs/faq/worker-subrequests/).
- **Unknown sizes stay unknown,** and a total says how many requests it covers.

**Counting**

- **Daily totals are kept for good, for the site and for each address. Single requests are kept for 90 days** (`OPENOPTIMIZE_CRAWLER_REQUEST_DAYS`).
- **A repeat is ignored.** A request is known by the sender's own id for it, or else by its second, address, status and user agent, as a digest. Two alike in one batch or file are two requests. The IP address is left out, because
  anyone with the rest could work it out from the digest. So is the size, which a server and the network in front of it count differently.
- **A day whose single requests were cleared out takes nothing more,** because a repeat could no longer be told. It is cleared out 90 days after something was last added to it, so an old log added today can be added again next week.
- **One job at a time counts a log,** a batch in each transaction, on a worker thread of its own. Its requests go in, the totals go up and the batch goes, or none of it. After a minute the next site has its turn.
- **A batch that can't be counted never holds up the rest.** The job carries on with the others, and it is tried again every five minutes for about an hour. Then it is let go, and its file and the site's log say how many requests were lost.
  The worker's housekeeping also finds anything left waiting with no job.
- **An address past the two millionth is counted with the others past it.** Something passing itself off as a crawler can make them up without end.

**Letting go**

- **Deleting a site lets go of its log at once** and a job clears it out in parts, as it can be millions of rows. The workspace's export has the counted figures and no secret.

## Consequences

- The name is only what a crawler says. Until 0186 every one is "can't be checked".
- A crawler that gives a browser's name is taken for a person and dropped.
- Two different crawlers with the same name asking for one address in the same second, sent in separate batches without ids, count once.
- The same request sent from two places, such as Cloudflare and the server's own log, counts twice when one gives it an id. A site should use one.
- Cached pages never reach the server, so a server's own log misses them. What sits in front of it doesn't.
- Two alike requests more than 50,000 different ones apart in a log that isn't in order of time count once.
- Measured on a made-up log of 400,000 lines, one in five from a crawler: about 27,000 to 31,000 lines read a second, 5,500 to 5,800 requests counted a second and no slower as it grew, and about 0.3 to 0.4 KB kept for each request.
- Not proved without a real account: that Cloudflare sends the secret when it tries the address out. Its docs say how to set a header, and not that this upload has it.
