# 0186: A crawler is checked the way its maker says, and its address is then dropped

**Status:** accepted (2026-12-31, issue #517). Follows [0185](0185-taking-in-what-crawlers-ask-for.md).

## Context

Anyone can send a request that says it is Googlebot. Makers give two ways to tell: a list of the addresses their crawler uses, and names in the DNS.
Some give neither. An IP address is personal data when it is a person's, so it should be held for as little time as the check needs.

## Decision

- **There are three answers.** *Verified*: the maker's own method says it is theirs. *Not verified*: everything the maker offers was asked and says it isn't. *Can't be checked*: anything else. The last is never shown as a fake.
- **Each crawler's method is data** (`crawlers/data/checks.json`), with a link to the maker's own page that gives it. A crawler with no official method isn't in it. A method known only from other people isn't used.
- **The lists come first, then the DNS.** The address must have a name of the maker's, and that name must lead back to the address, as anyone can give their own address any name.
- **Each of Google's crawlers is checked against its own group's list.** One of its lists has the addresses of anyone's programs on Google Cloud, so it is not used at all.
  See [Google's page](https://developers.google.com/crawling/docs/crawlers-fetchers/verify-google-requests).
- **It can't be checked, and isn't called a fake, when:** the maker says its list isn't complete ([Anthropic](https://claude.com/.well-known/sail)), the log has no address or one of a private network, the list hasn't been read for seven days, the DNS
  didn't answer, or the request is over 30 days old and today's list doesn't have it. A range that leaves a list still counts for 30 days.
- **A list is read once a day, and only while a request needs it.** An install with no crawler requests asks nobody. It goes through the guarded fetcher. One that is empty, unreadable or has a range too wide to be real is not believed, and
  the one before stays. After a failure it rests for an hour. All the lists a batch needs share 45 seconds, and its DNS questions 20.
- **It is done by the job that counts, before its transaction.** Nothing is held while other servers are asked.
- **The IP address waits with the request until then and is deleted with it,** normally within a minute. It is only passed on for a crawler that can be checked. If the worker is stopped, the housekeeping takes it off after a day and the request counts as can't be checked.
  The answers from the DNS are remembered for an hour, in memory only.

## Consequences

- A server behind a proxy that logs the proxy's address will show its crawlers as not verified. It has to log the visitor's address instead.
- Verified means the maker, and not always the crawler: some makers' lists cover several of theirs.
- The reverse DNS question tells the install's own name server which address asked. It is only asked for a crawler whose maker gives that method, when the lists didn't settle it.
- What was decided when a request was counted stays. It isn't checked again later.
- Read once from the real lists: all 37 were read, in about two seconds.
