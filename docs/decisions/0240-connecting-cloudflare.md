# 0240: Connecting Cloudflare with a token used once

**Status:** accepted (2027-01-02, issue #517). Adds to [0185](0185-taking-in-what-crawlers-ask-for.md).

## Context

The Worker that counts crawlers had to be downloaded, pasted into Cloudflare and given a route by hand. Cloudflare's API can do all of it, with a token that could also do harm: it can replace any Worker in the account.

## Decision

- **The token is used for one request and forgotten.** It is in no row, job, log, answer or export. So everything happens while the person waits, with a minute for all of it. Removing needs a token again. Cloudflare's own words are never passed on, as they could quote what was sent.
- **Four permissions:** Workers Scripts: Edit, Workers Routes: Edit, Zone: Read and, if the person likes, DNS: Read. Without the last, the site not going through Cloudflare can't be noticed, and the screen says so.
- **Only `api.cloudflare.com` is called,** and no redirect is followed.
- **Everything is looked at before anything is changed.** It stops when a route that could meet the site's has another Worker or none, when a Worker's custom domain or Pages serves the host, or when the host isn't proxied. A more specific route would win over theirs without changing it, but their Worker would stop running there, which is the same harm.
- **Ours has both our name and our tag.** The name is made from the install's address and the site's id, so two sites or two installs never share one. A copy of an install has the same ids, which is why the address is in it. An install that moves has to have its old Worker deleted by hand: from here it can't be told from someone else's.
- **Creating, not replacing.** A Worker is made with the call that fails when the name is in use, and only then given its code. The older call to upload a script writes over whatever has that name.
- **Only what a run made is undone,** the routes before the Worker. When an answer is lost, what was asked for is looked up. A Worker that was there before keeps its new version, which works.
- **The home page's host only,** on the paths the site covers. Its other hosts can be in other accounts, and the twin with or without `www` usually only redirects.
- **Fail open is tried, and never assumed.** Cloudflare documents it as a switch in the dashboard and not in its API. It is set only when Cloudflare's answer about a route has the field `request_limit_fail_open`, and counts as done only when a later answer says so. Otherwise the screen tells the person to set it. Leaving the site without the Worker was the other choice, and would make the button useless if the field is gone.
- **One at a time for each site,** by a time on its row, as no transaction can be open while Cloudflare is asked.
- What is stored is the domain, the Worker's name, its routes, when, and whether it fails open. It is exported and deleted with the site's log.

## Consequences

- Deleting a site, or stopping its data, leaves the Worker in Cloudflare. It goes on passing requests through, and what it sends is refused. The guide says to remove it first.
- The fakes in the tests answer as Cloudflare's reference says. Nothing but a real account shows whether it does.
