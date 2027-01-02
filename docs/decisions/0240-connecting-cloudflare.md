# 0240: Connecting Cloudflare with a token used once

**Status:** accepted (2027-01-02, issue #517). Adds to [0185](0185-taking-in-what-crawlers-ask-for.md).

## Context

The Worker that counts crawlers had to be downloaded, pasted into Cloudflare and given a route by hand. Cloudflare's API can do all of it, with a token that could also do harm: it can replace any Worker in the account.

## Decision

- **The token is used for one request and forgotten.** It is in no row, job, log, answer or export. So everything happens while the person waits, with a minute for all of it. Removing needs a token again. Cloudflare's own words are never passed on, as they could quote what was sent.
- **Four permissions:** Workers Scripts: Edit, Workers Routes: Edit, Zone: Read and, if the person likes, DNS: Read. Without the last, the site not going through Cloudflare can't be noticed, and the screen says so.
- **Only `api.cloudflare.com` is called,** and no redirect is followed.
- **Everything is looked at before anything is changed.** It stops when a route that could meet the site's has another Worker or none, when a Worker's custom domain or Pages serves the host, or when the host isn't proxied. A more specific route would win over theirs without changing it, but their Worker would stop running there, which is the same harm.
- **Ours has both our name and our tag.** The name is made from the install's address and the site's id, so two sites or two installs never share one. A copy of an install has the same ids, which is why the address is in it. A Worker under another of these names can't be told from someone else's, so it is never touched.
- **Creating, not replacing.** A Worker is made with the call that fails when the name is in use, and only then given its code. The older call to upload a script writes over whatever has that name.
- **Only what a run made is undone,** the routes before the Worker. When an answer is lost, what was asked for is looked up. While a route is left or may be, the Worker stays too, as a route to a Worker that is gone could break the site. A Worker that was there before keeps its new version, which works.
- **Connecting again tidies up.** Routes we have a record of adding, for what the site no longer covers, go once the new ones are in and saved. A route someone led to our Worker themselves is left and named. One with exactly a pattern we want is taken on as ours, and may go in a later tidy: it can't be told from one of ours left by a run that couldn't be undone.
- **One domain at a time.** A site moved to another domain, or an install moved to another address, has to be removed first. Going on would lose the only record of what is there. As a domain can leave Cloudflare, the record can also be let go of with no token.
- **Paths are compared decoded,** as one address can be written two ways. One that can't be decoded for certain counts as meeting the site's, and so does a list Cloudflare says is longer than what it sent.
- **The home page's host only,** on the paths the site covers. Its other hosts can be in other accounts, and the twin with or without `www` usually only redirects.
- **Fail open is asked for, and never assumed.** Cloudflare's reference leaves it out, but [its changelog](https://developers.cloudflare.com/changelog/post/2025-04-15-workers-api-fixes/) shows `request_limit_fail_open` in the answer to writing a route. So a new route is made with it, and once more without it if that is plainly refused. A route from before is changed only when Cloudflare's answer has the field. It counts as done only when an answer says so. Otherwise the screen tells the person to set it.
- **One at a time for each site,** by a time on its row, as no transaction can be open while Cloudflare is asked.
- What is stored is the domain, the Worker's name, its routes, when, and whether it fails open. It is exported and deleted with the site's log.

## Consequences

- Deleting a site, or stopping its data, leaves the Worker in Cloudflare. It goes on passing requests through, and what it sends is refused. The guide says to remove it first.
- The fakes in the tests answer as Cloudflare's reference says. Nothing but a real account shows whether it does.
