---
title: API, webhooks and agents
description: Create briefs, score drafts and send them to WordPress from your own scripts and AI agents, and be told when a brief is ready.
---

OpenOptimize has an API for scripts, content systems and AI agents. With it
you can create a brief, read its terms and status, list your briefs, score
a draft and send it to WordPress. Webhooks tell another system when a brief is
ready or a draft is sent, so it does not have to keep asking.

Everything here works inside one workspace. A token or a webhook never sees
another workspace's briefs.

## Make an access token

Only an owner or admin can make tokens. A token can do what the person who
made it can do now: if they become a viewer it only reads, and if they lose
the workspace it stops. See [People and accounts](people.md).

1. Open **Settings → API and webhooks**.
2. Under **Access tokens**, choose **New token** and give it a name, such as
   the script or agent that will use it.
3. Copy the token. It starts with `oo_` and is shown only this once. If you
   lose it, revoke it and make another.

The list shows each token's name, the first few characters, who made it and
when it was last used. **Revoke** stops a token at once.

![Settings → API and webhooks showing the API address, an Access tokens list with a New token button and an active token, and a Webhooks list with an Add webhook button.](./images/api-settings.webp)

When someone is removed from the workspace, every token they made is revoked
too, so a script using one of them stops. Make a new token for it, made by
someone who is staying. Their webhooks are turned off and pending deliveries
are canceled.

Treat a token like a password. Anyone who has it can read and create briefs in
your workspace and send drafts to your WordPress sites, and creating a brief runs searches that
[cost money](install.md#what-searches-cost).

## Call the API

The API's address is shown at the top of **Settings → API and webhooks**. It is your
install's address followed by `/api/v1`. Send the token in the
`Authorization` header:

```bash
curl -H "Authorization: Bearer $OPENOPTIMIZE_TOKEN" \
  https://openoptimize.example.com/api/v1/briefs
```

| What | Request |
| --- | --- |
| Check the token | `GET /api/v1/me` |
| Countries and versions | `GET /api/v1/meta` |
| List briefs, newest first | `GET /api/v1/briefs?q=&state=ready&folder=&tag=&page=1&page_size=50` |
| List folders or tags | `GET /api/v1/folders`, `GET /api/v1/tags` |
| Create a brief | `POST /api/v1/briefs` with `{"keyword": "sourdough starter", "country": "AU"}`, and optionally `"folder"` and `"tags"` ids |
| Read a brief, its status and terms | `GET /api/v1/briefs/{id}` |
| Also cover related searches, while choosing pages | `POST /api/v1/briefs/{id}/also` with `{"also": [...], "urls": [...]}` |
| Choose the pages a brief reads | `POST /api/v1/briefs/{id}/pages` with `{"urls": [...]}`, and optionally `"added": [...]` |
| Read a draft and its page fields | `GET /api/v1/briefs/{id}/draft` |
| Fetch an image of a draft | `GET /api/v1/uploads/{id}` |
| Save a draft and its page fields | `PUT /api/v1/briefs/{id}/draft` with `{"doc": {...}, "revision": 3}` and any of `seo_title`, `description`, `slug`, `properties` |
| Score a draft | `POST /api/v1/briefs/{id}/score` |
| Read a draft's AI search score | `GET /api/v1/briefs/{id}/ai-score` |
| Set your own length and structure targets | `PATCH /api/v1/briefs/{id}/targets` with any of `words`, `subheadings`, `paragraphs`, `images` |
| List the pages a draft could link to | `GET /api/v1/briefs/{id}/links` |
| Link to one of them | `POST /api/v1/briefs/{id}/links` with `{"address": "https://example.com/page", "revision": 3}`, and optionally `"place"` |
| Skip one, or bring it back | `PUT /api/v1/briefs/{id}/links/skipped` with `{"address": "https://example.com/page", "skipped": true}` |
| Mark a draft done, or undo it | `PUT /api/v1/briefs/{id}/done` with `{"done": true}` |
| List the connected WordPress sites | `GET /api/v1/connections` |
| Choose a site for a brief and how it is filed | `PUT /api/v1/briefs/{id}/publications/{connection}` with any of `status`, `date`, `post_type`, `categories`, `tags` |
| Send a draft to WordPress | `POST /api/v1/briefs/{id}/publications/{connection}/send` |
| Read where a brief is sent | `GET /api/v1/briefs/{id}/publications` |
| Read one of those and its sends | `GET /api/v1/publications/{id}` |
| List the sites | `GET /api/v1/sites` |
| See what Search Console data a site has | `GET /api/v1/sites/{id}/search-console` |
| Query it | `POST /api/v1/sites/{id}/search-console/query`, as [below](#query-search-console) |
| Read its [Google Analytics](google-analytics.md) figures | `GET /api/v1/sites/{id}/analytics`, as [below](#read-google-analytics) |
| List missing pages people land on | `GET /api/v1/sites/{id}/analytics/not-found` with any of `start`, `end`, `compare`, `q`, `limit`, `offset` |
| List the search reports | `GET /api/v1/sites/{id}/reports` |
| Run one | `POST /api/v1/sites/{id}/reports/{key}`, as [below](#read-the-search-reports) |
| List what changed on a site | `GET /api/v1/sites/{id}/changes`, as [below](#read-what-changed) |
| List how its pages changed | `GET /api/v1/sites/{id}/page-changes` |
| Read what a page said before and after | `GET /api/v1/sites/{id}/page-changes/{change}` |
| See what Google's search updates did | `GET /api/v1/sites/{id}/search-updates` |
| List its SEO tests | `GET /api/v1/sites/{id}/seo-tests` |
| Read what one found | `GET /api/v1/sites/{id}/seo-tests/{test}` |
| List pages that moved | `GET /api/v1/sites/{id}/moves` |
| See which crawlers read a site | `GET /api/v1/sites/{id}/crawlers`, as [below](#see-what-crawlers-did) |
| List what they asked for | `GET /api/v1/sites/{id}/crawlers/pages`, `/ai`, `/not-visited` or `/not-found` |
| See who asked for one page | `GET /api/v1/sites/{id}/crawlers/page?address=https://example.com/page` |
| Read what to fix in a site's internal links | `GET /api/v1/sites/{id}/internal-links?show=broken`, as [below](#read-internal-links) |
| Read the links to and from one page | `GET /api/v1/sites/{id}/page-links?address=https://example.com/page` |
| List the pages that should link to it | `GET /api/v1/sites/{id}/page-linkers?address=https://example.com/page` |
| See how many pages Google has indexed | `GET /api/v1/sites/{id}/indexing` |
| List the pages by how they stand | `GET /api/v1/sites/{id}/indexing/pages?status=not-indexed&need=dropped` |
| Read what Google says of one page | `GET /api/v1/sites/{id}/indexing/page?address=https://example.com/page` |
| List the site's sitemaps | `GET /api/v1/sites/{id}/indexing/sitemaps` |
| Read the site's Core Web Vitals | `GET /api/v1/sites/{id}/web-vitals` |
| List the pages by theirs | `GET /api/v1/sites/{id}/web-vitals/pages?device=phone&state=fails` |
| Read one page's | `GET /api/v1/sites/{id}/web-vitals/page?address=https://example.com/page` |
| List its page groups and keyword groups | `GET /api/v1/sites/{id}/groups` |
| See how each group did | `GET /api/v1/sites/{id}/groups/figures`, as [below](#groups-branded-and-anonymized-queries) |
| Compare branded searches with the rest | `GET /api/v1/sites/{id}/branded` |
| See how much search Google anonymizes | `GET /api/v1/sites/{id}/anonymized-queries` |
| Read its [Bing](bing.md) figures | `GET /api/v1/sites/{id}/bing` with `what` as `totals`, `queries`, `pages`, `crawl`, `issues` or `links`, and `limit` and `offset`. `start` and `end` apply to totals, queries, pages and crawl |
| List groups of sites | `GET /api/v1/site-groups` |
| Compare every site | `GET /api/v1/all-sites`, as [below](#compare-several-sites) |
| See which sites need attention | `GET /api/v1/all-sites/attention` |
| See what rose and fell across sites | `GET /api/v1/all-sites/across` |
| List the sites that moved | `GET /api/v1/site-moves` |
| See how a move went | `GET /api/v1/site-moves/{id}` |
| List the reports built on a site | `GET /api/v1/sites/{id}/site-reports` |
| Read what one says | `GET /api/v1/site-reports/{id}`, as [below](#read-a-report-you-built) |
| List the links that share a site | `GET /api/v1/sites/{id}/links` |

`folder` takes a folder's id, or `none` for briefs in no folder, and `tag` a
tag's id. Folders and tags are made in the app, under **Folders and tags** on
the briefs list.

A new brief starts as `queued`, then `building`. It ends as `ready` or
`failed`, or as `choosing` if you asked to choose the pages yourself
(`"choose_pages": true`), just as in the app.
The API and app share a limit of five queued or building briefs per workspace
by default. A brief in `choosing` takes no slot until you submit its pages.
When all slots are taken, the request returns HTTP 429.

While a brief is `choosing`, `found` lists the pages to pick from and `related`
the searches Google relates to the keyword that the brief does not cover yet.
Send some of them as `also` to have them searched as well. Each costs one more
search. The brief goes back to `choosing` with their results in `found`. `urls`
are the pages picked so far, which come back with `ticked` set. If a search
fails, the brief is `choosing` again with what it had, and `error` says why.

To read pages that are not in the list, send their addresses as `added` beside
`urls`, both when choosing pages and when covering related searches. They count
like the others. Send any you only want listed, to pick later, as `unticked`.
`pages_added` lists every address added to a brief, and `pages` the ones it
reads. `found` can list fewer than the three pages a brief needs: add your own
to make them up. If too few of the pages you pick can be read, the brief goes
back to `choosing`: `error` says so, and each page's `note` in `found` says why.

A brief's answer includes `cost`: what its builds and imports have cost so
far, in US dollars, split into search, AI answers and pages. It is `null`
when the token was made by someone who is not an owner or admin. If the workspace
has a monthly budget and creating a brief, choosing its pages or covering more searches could take the
month over it, the request returns HTTP 409 with the estimate and the budget
left under `budget`, and nothing starts. A token made by an owner or admin can send the
same request again with `?over_budget=true` to go ahead. See
[Usage and budget](usage.md).

The AI search score is separate from the content score. It is worked out from the
saved draft and the last check made in the app, and reading it never starts a check
or costs anything. Before the first check `score` is `null` and `why` is
`unchecked`. `out_of_date` says the draft was saved again since.

To score a draft, send it in one of two forms, with the SEO title and meta
description if you have them:

```json
{
  "blocks": [
    {"type": "h1", "text": "How to make a sourdough starter"},
    {"type": "p", "text": "A sourdough starter is flour and water..."},
    {"type": "h2", "text": "Feeding your starter"},
    {"type": "li", "text": "Discard half before each feed"}
  ],
  "seo_title": "How to make a sourdough starter",
  "description": "Make a sourdough starter at home in a week."
}
```

Block types are `h1`, `h2`, `h3`, `p`, `li`, `quote` and `image`. You can
send `doc` instead of `blocks`: the draft as the editor saves it. The score
is the same one the editor shows, with each term's count and target range and
the list of next steps. Scoring through the API does not change the draft
saved in OpenOptimize.

A draft's page fields are saved with it. The SEO title and meta description
are scored. The rest are not: `slug` (lower case letters, digits and hyphens,
up to 200 characters, empty until someone sets one) and `properties`:

```json
{
  "slug": "sourdough-starter",
  "properties": {
    "excerpt": "How to make a starter at home.",
    "featured": {"mode": "first", "image": null, "alt": "A jar of starter"},
    "social": {"title": "", "description": "", "image": {"mode": "featured", "image": null}}
  }
}
```

A slug the server will not take does not stop the rest of the save: the title, description, text and other properties are saved, the draft keeps the slug it had, and the answer's `slug_note` says why (it is `null` otherwise). Check it after a save that sends a slug.

A save by a token whose maker cannot write is refused with 403, and the message names each of these fields the save carried, such as "so the slug and excerpt were not saved" (or "was" for one field).

`featured.mode` is `first` (the first image in the draft, the default), `none`
or `chosen`. `image` is an upload id of the same brief and goes only with
`chosen`. Reading a draft also gives `featured.resolved`: the image `first` or
`chosen` comes to, as `{id, url, alt}`; for an uploaded image `url` is
`/api/v1/uploads/{id}`, which a token can fetch (so can the `/api/uploads/{id}`
addresses inside `doc`, once you swap the prefix).

`social` is what a shared link shows. A blank `title` or `description` uses the
SEO title or meta description. `image.mode` is `featured` (the featured image,
the default) or `chosen`, with an upload id in `image`, and `image.resolved`
says which image that comes to.

Send the `revision` you read: a draft
changed since is refused with HTTP 409. Any field you leave out, including any
key inside `properties`, `featured` or `social`, is kept as it is; an empty string
clears it. The token's owner must be able to edit the draft.

A brief's `done` is null, or `{"at", "by", "edited_since"}` once its draft is
marked done. Marking a draft done is a label the team sets: it never changes
the score. `state=done` lists the briefs whose draft is done. The token's
owner must be able to edit the draft.

A brief's `targets` are the ones a person set in place of the ranking pages'
own. Each is null until someone does:

```json
{
  "targets": {
    "words": {"goal": 1200, "original": {"min": 900, "max": 3000}},
    "subheadings": null,
    "paragraphs": {"min": 5, "max": 12, "original": {"min": 18, "max": 41}},
    "images": {"min": 1, "max": 4, "original": null}
  }
}
```

`original` is what the ranking pages gave, or null when they gave no range. To
change one, send `{"words": 1200}` or `{"paragraphs": {"min": 5, "max": 12}}`.
Send null to put the ranking pages' own back. Any you leave out stay as they
are. The draft is scored again at once. A word goal never moves the score. A
score against a changed range does not compare with the ranking pages' scores,
so say so when you report one. The brief must be `ready`, and the token's owner
must be able to change it.

Reading a brief also gives `facts`: the sentences that at least two AI
answers said for its keyword, each with the engines that said it (`sources`),
how many answers (`answers`), and whether the writer marked it as covered in
the draft (`ticked`). The marks are the writer's own checklist, the same ones
the editor shows. They count in the AI search score, not in the content score.
`ignored` is true for a fact someone set aside as not for this draft. Leave it
out of what you suggest. It still counts as not covered. The AI search score's
`points` have `ignored` too.

`unanswered_engines` lists the engines that gave no usable answer when the
brief was built, so no facts come from them. Google having no AI Mode answer
for a search is not counted. They are named as in `sources`:
`chat_gpt`, `gemini` and `ai_mode`, and in briefs built before
Perplexity and Claude were dropped, `perplexity` and `claude` too. The list is
usually empty.

### Link a draft to your other pages

`GET /api/v1/briefs/{id}/links` gives every page of the brief's site that shares its terms, the most related first, up to 500. The
site's pages must have been [read](read-your-site.md). Each page has a `state`:

| State | Meaning |
|---|---|
| `good` | The draft has the page's own words |
| `check` | The draft only has a term of the brief, or a few words, also in the page's title, main heading or target keyword. Read the sentence before you link it |
| `no_words` | Nothing in the draft fits yet. `phrase` is two to four words from the page's title or main heading to try writing, or null when none would fit in a sentence |
| `linked` | The draft links to it already |
| `skipped` | Someone set it aside |

`terms` says why a page is listed. `place` is the best place for the link and `places` is every one. Look each up in the answer's own
`places` for its `words` and `sentence`.

To add a link, send the page's `address` and the draft's `revision`, and a `place` if you don't want the best one. A `check` page needs a
`place`, so nothing is linked in a sentence you haven't read. The words stay as they are
and the score doesn't change. After each link, read the list again: the best place for the next page may have changed. To take a link out, save the draft
without it.

No AI chooses these, so the same draft gives the same list. If you use an AI agent, it can weigh them up by meaning. Only a token made by an owner or admin is told
how often a Search Console search was shown. For anyone else a search has `other` as its `source`.

### Send a draft to WordPress

An owner or admin connects the site first, in **Settings → Integrations**. A
token can't connect one, and never sees its password.

```bash
curl -X POST -H "Authorization: Bearer $OPENOPTIMIZE_TOKEN" \
  -H "Content-Type: application/json" -d '{}' \
  https://openoptimize.example.com/api/v1/briefs/$BRIEF/publications/$CONNECTION/send
```

The first send makes a post, and later ones update it. It goes as a draft
unless you ask for another status, by WordPress's own names: `draft`,
`pending`, `future` (scheduled, with a `date`), `publish` or `private`. A `date`
is by the site's own clock, such as `2027-01-05T09:00`. Categories and tags are
given as WordPress has them: `{"id": 3, "name": "Gutters"}`. They all go in
`settings`, such as `{"settings": {"status": "pending"}}`, and are kept for the
next send.

The answer is the attempt, with `status` as `sending`. Read
`/api/v1/publications/{publication_id}` until the newest of its `attempts` is:

- `sent`: `link` is the post. `left_out` lists anything the site did not take.
  With `older` in it, an earlier try had reached WordPress after all, and the
  post lacks the changes made since: send again.
- `failed`: `error` says why. Nothing was sent.
- `conflict`: the post is not as the last send left it, so nothing was
  written. Someone may have edited it in WordPress, put it in the Trash or
  published it. Or `why` is `exists`: this would be the first send, and the page the
  draft came from, or a post with its slug, is on the site already. `found` says which.
  When `found.by` is `near`, only the part after the `?` differs from the page the draft came from,
  so it can be another page.
  With `unchecked`, the site couldn't be looked through for one.
  The publication's `conflict` says why, and lists `choices`.
  Each is a body to send again with:

```json
{
  "why": "changed",
  "detail": "The post was changed in WordPress after it was last sent. Nothing was sent.",
  "keeps_versions": true,
  "choices": [{"overwrite": "5f2b…"}, {"as_new": true}]
}
```

A conflict also says what updating the post would do:

- `moves`: the address of a published or private post as it `was`, and as it would be `now`. You
  always get this before a post moves, even if you sent `live`. If the draft's slug has changed
  again when you answer, you are asked again.
- `status_change`: the same for its status, such as `pending` to `draft`.
- `replaces`: the fields this draft would write over, such as `title`, `content` and `seo_title`.

Each is null or empty when there is nothing to say. After `unchecked`, the choice
without `as_new` tries again: `{}`, or `{"live": true}` if the draft was to go live.

`overwrite` writes over the version that was found, and not one saved after it.
After `exists`, it links the draft to that post and updates it, now and from then on.
`as_new` makes a new post and leaves the old one where it is. You can also give it on a
first send, to make a new draft without looking for one that is there. If the new one
starts as a draft, the publication's `status` setting becomes `draft` too.

**Going live.** A token can publish, schedule or change a live post only where
the connection has **Access tokens can publish live** on, which it is not to begin
with. Otherwise the answer is HTTP 403. The send must also carry
`{"live": true}`, so a script can't publish by accident because someone chose
**Published** on screen. Without it the answer is HTTP 409. Give the `revision`
of the draft you read as well: if someone has saved the draft since, nothing is
sent.

The full description of every request and answer is in
[`openapi.json`](https://github.com/OpenOptimize/openoptimize/blob/main/docs/api/openapi.json),
and your install serves it at `/api/v1/openapi.json`. Errors come back as
`{"detail": "..."}` with a plain message.

## Get told when a brief is ready

1. Under **Webhooks**, choose **Add webhook**.
2. Enter the https address that should receive it, and pick the events. For alerts only, pick none:
   - **brief.ready**: the brief is built and can be scored against.
   - **brief.failed**: the build or an extra search failed. A brief that was
     being rebuilt keeps what it had and says why in `error`. One whose pages
     were being chosen can be back in `choosing`, for you to change them.
   - **brief.choosing**: the search is done and the pages are waiting to be
     chosen.
   - **draft.done**: a draft was marked done. Undoing it sends nothing.
   - **publication.sent**: a draft was sent to WordPress, from the app or the API.
   - **publication.failed**: a send failed, or stopped because the post was
     changed in WordPress. `error` says why.
3. Copy the signing secret. It starts with `whsec_` and is shown only this
   once.

![The Add webhook dialog with a URL field, a checkbox for each of the six events, brief.ready and brief.failed selected, and an Add webhook button.](./images/api-webhook-dialog.webp)

**Send test** sends a `ping` event. The list under each webhook shows its
recent deliveries: the event, whether it arrived, the answer your receiver
gave and when it will be tried again. If the server's encryption key changed and
the webhook's secret can no longer be read, the delivery fails at once, with
no retries. Turn the webhook off and add it again. Expand a delivery to see each recorded
attempt and its result.

Each delivery is a `POST` with a JSON body:

```json
{
  "id": "a delivery id",
  "event": "brief.ready",
  "created": "2026-12-17T03:12:00+00:00",
  "workspace": "your workspace id",
  "brief": {"id": "...", "keyword": "sourdough starter", "status": "ready", "score": null, "...": "..."}
}
```

The two WordPress events also carry `publication`. `status` and `link` are the
post's as it now stands there, and are empty if there is none:

```json
{
  "event": "publication.sent",
  "publication": {
    "id": "...", "attempt_id": "...", "brief_id": "...", "connection_id": "...",
    "status": "draft", "link": "https://example.com/?p=23",
    "left_out": {}, "error": ""
  },
  "...": "..."
}
```

#### Alerts

To send a site's [alerts](alerts.md) to a webhook, choose it under **Send alerts to** in the
site's Alerts, under **Settings**. It gets `alerts.changed` whatever events are picked here, so
one used only for alerts can have none. There is no `brief`:

```json
{
  "event": "alerts.changed",
  "alerts": [
    {
      "id": "...", "news": "new", "severity": "look", "check": "search.clicks-fell",
      "site": {"id": "...", "name": "Example", "address": "https://example.com/"},
      "title": "Clicks fell 40%", "what": "...", "figures": ["..."],
      "began": "2026-12-08", "found": "2026-12-10", "day": "2026-12-14", "url": "..."
    }
  ],
  "...": "..."
}
```

`news` is `new`, or `over` for one that has ended. `severity` is `look` (Needs a look), `watch` or
`good` (Good news). `began` is `null` unless it is known to have begun before the day it was `found`. A test from that screen has `"test": true` and no alerts.

With **Weekly summary** ticked there, it also gets `summary.ready` once a week:

```json
{
  "event": "summary.ready",
  "sites": [
    {
      "site": {"id": "...", "name": "Example", "address": "https://example.com/"},
      "week": {
        "start": "2026-12-08", "end": "2026-12-14",
        "clicks": {"now": 245, "before": 210}, "impressions": {"now": 9100, "before": 8800},
        "days_missing": {"now": 0, "before": 0},
        "pages": {"rose": [{"name": "...", "clicks": {"now": 210, "before": 70}}], "fell": []},
        "searches": {"rose": [], "fell": []}
      },
      "note": "", "open_alerts": 1, "alerts": [{"...": "..."}],
      "posts": [{"what": "Published", "title": "...", "link": "..."}], "posts_total": 1
    }
  ],
  "...": "..."
}
```

A figure is `null` when a day of its week is missing, and so are `pages` and `searches`: that isn't 0. With
no week at all, `week` is `null` and `note` says why. Each list has up to five, and `posts_total` counts every post.

Any status from 200 to 299 counts as delivered. OpenOptimize closes the
response without reading its body. The address lookup and the HTTP request
share a total deadline of 10 seconds. Other HTTP statuses, connection errors
and temporary DNS errors are retried after 1 minute, 5 minutes, 30 minutes,
2 hours, 6 hours and 12 hours. A host that does not exist is retried for the
first four tries, in case it is new, then fails the delivery. A disallowed
address fails the delivery right away. Redirects are not followed.
**Turn off** cancels pending deliveries. The delivery history stays in the list.

Only one attempt of a delivery is sent at a time. A delivery can still arrive
more than once: if OpenOptimize stops after your receiver answered but before
it recorded the answer, for example while restarting, it sends the delivery
again. Deduplicate on its ID, as below.

### Check the signature

Every delivery has an `OpenOptimize-Signature` header like
`t=1765941120,v1=5f2b…`. `v1` is an HMAC-SHA256, in hex, of the `t` value, a
period and the raw body, keyed with the signing secret. Verify the
signature and require a recent timestamp before using the body. This Python
function checks both and returns the signed delivery ID.

```python
import hashlib
import hmac
import json
import time

def verified_delivery(secret: str, signature: str, body: bytes, header_id: str | None) -> str | None:
    try:
        parts = dict(part.split("=", 1) for part in signature.split(","))
        timestamp, digest = parts["t"], parts["v1"]
        if abs(int(time.time()) - int(timestamp)) > 300:
            return None
        signed = timestamp.encode() + b"." + body
        expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, digest):
            return None
        payload = json.loads(body)
    except (AttributeError, KeyError, ValueError, TypeError):
        return None
    delivery_id = payload.get("id") if isinstance(payload, dict) else None
    if not isinstance(delivery_id, str) or not delivery_id:
        return None
    if header_id is not None and header_id != delivery_id:
        return None
    return delivery_id
```

Pass the `OpenOptimize-Delivery` header as `header_id` if present. Use the
verified body's `id` as a durable deduplication key and record it atomically
with the work. A repeated delivery with the same ID can then receive a 2xx
response without processing it again. Use the verified body's `event` to
decide what to do.

### Addresses inside your own network

A webhook must use https and a public address, so it cannot be pointed at the
server's own network. Each attempt connects to an address checked during its
lookup and verifies the TLS certificate against the receiver's hostname. If
your receiver is on the same network as
OpenOptimize, the person who runs the server can allow it by setting
`OPENOPTIMIZE_WEBHOOKS_ALLOW_PRIVATE=1`. This also permits HTTP for those installs.

Webhooks always connect directly to the receiver and ignore `HTTPS_PROXY` and
other proxy settings, so the address check covers the connection that is made.
If your server reaches the internet only through a proxy, it can't send
webhooks.

## Query Search Console

Ask anything of the [Search Console figures](search-console.md) stored for a site. Nothing is
asked of Google, so it is free and can go back further than Google's 16 months. The token
has to be made by an owner or admin.

```json
{
  "start": "2026-11-01",
  "end": "2026-11-28",
  "compare": "previous",
  "dimensions": ["query", "page"],
  "filters": [
    { "dimension": "country", "values": ["aus"] },
    { "dimension": "device", "values": ["mobile"] },
    { "dimension": "query", "operator": "contains", "values": ["gutter"] }
  ],
  "limits": [{ "metric": "impressions", "at_least": 50 }],
  "sort": "clicks_change",
  "descending": false,
  "limit": 100
}
```

| Field | What it takes |
| --- | --- |
| `source` | `web` (the default), `image`, `video`, `news`, `discover`, `google-news`, `multimodal`, or `web-ai`, `multimodal-ai` and `discover-ai` for generative AI |
| `start`, `end` | Days. Left out, the newest 28 final days |
| `compare` | `previous` for as many days just before, `last_year` for 364 days earlier, or `{"start", "end"}` |
| `dimensions` | Any of `page`, `query`, `country`, `device`, `appearance`, `brand`, and one of `day`, `week`, `month`, `hour`. With none, you get the total |
| `filters` | All must hold. `operator` is `equals` (the default), `contains`, `starts_with` or `matches` (a regular expression), or one of those after `not_` |
| `where` | Conditions joined with "and" or "or", as [below](#ask-about-a-group-or-join-conditions) |
| `limits` | Only rows with a figure `at_least` or `at_most` so much |
| `sort`, `descending` | A figure, a change such as `clicks_change`, or a dimension |
| `limit`, `offset` | Up to 5,000 rows at a time |
| `property_id` | One of the site's properties whole, instead of the site |
| `newest` | `true` for the days Google is still counting, by day and page only |

**Read what comes with the rows before using them:**

- `whole` is the total, counted in the same way as the rows. When `partial` is true, the rows can add up to less than it. Google leaves
  rare searches out of most splits, and days can be missing. `whole` has a `partial` of its own.
  Days that were never imported, such as those before your first import, make both partial. Days Google hasn't
  finished counting don't: `last_final` in `days` is the newest it has.
- `counted` says whether impressions are counted by `property`, as in Search Console's chart, or by
  `page`, which gives more. Never compare one with the other.
- `days` has the days that are missing or that Google cut short. When one of the site's properties has
  nothing for some of the days, `notes` names it: its pages can look as if they gained or lost clicks.
- `notes` says all of this in words.
- `matched` adds up every row that matches, not only those given. It is empty by `appearance`, because one
  result can have several, and when nothing was imported for the dates: that is unknown, not 0. `previous` is empty when
  nothing was imported for the dates compared with.

Google doesn't give every combination: hours go with pages and nothing else, for example. A question
with no answer gets a 400 that lists the splits there are. So does one for a split Google refused
when it was imported, such as generative AI by query. A field that isn't in the table gets a 422
that names it.

## Read Google Analytics

Ask for a site's visits, split one way at a time. It reads what was imported and never calls
Google. The token has to be made by an owner or admin.

```bash
curl -H "Authorization: Bearer $OPENOPTIMIZE_TOKEN" \
  "https://openoptimize.example.com/api/v1/sites/SITE_ID/analytics?what=channels&compare=previous"
```

| Field | What it takes |
| --- | --- |
| `what` | `dates` (the default), `channels`, `sources`, `ai`, `pages`, `countries`, `devices` or `events` |
| `start`, `end` | Days. Left out, the newest 28 finished days |
| `compare` | `previous` for as many days just before, or `last_year` for 364 days earlier |
| `only`, `value` | Count one row's visits, such as `only=channel&value=Direct`. Then `what` can be `pages` or `dates`. `only=ai` alone is every AI tool |
| `page` | Count only visits that began on this address |
| `q` | Only rows whose name has all of these words |
| `sort`, `descending` | `name`, `sessions`, `new_people`, `engagement`, `key_events` or `revenue` |
| `limit`, `offset` | Up to 1,000 rows at a time |

`total` is every visit that matches, not the sum of the rows. A figure that is `null` is
unknown, never 0. `notes` says in words what is missing: read it before using the figures.

These are visits from everywhere, so don't match them to clicks in Search Console. Google
never says which search a visit or a key event came from.

### Ask about a group, or join conditions

`where` takes the conditions the app's own filters use, beside `filters`. A list means all must hold.
`{"any": [...]}` means one is enough, and either can hold one more level:

```json
{
  "dimensions": ["query"],
  "where": {
    "any": [
      { "on": "page_group", "operator": "is", "value": "5f0c..." },
      { "all": [
        { "on": "branded", "operator": "is", "value": "no" },
        { "on": "query_words", "operator": "at_least", "value": 4 }
      ] }
    ]
  }
}
```

| `on` | What it takes |
| --- | --- |
| `page_group`, `query_group` | A group's id, or `priority` for every group marked as one |
| `tag` | The id of a brief tag, for the pages of those briefs |
| `branded` | `yes` or `no`, by the site's own brand words. `brand` in `filters` is Google's split |
| `query`, `address` | Text, with `is`, `in`, `contains`, `starts_with`, `ends_with` or `matches`, or a `not_` version |
| `query_is` | `question`, `buying`, `comparison` or `near_me` |
| `query_words` | How many words, with `at_least`, `at_most`, or `between` with `to` |
| `country`, `device` | As in `filters` |

Use `values` in place of `value` for several. For conditions on clicks and other figures, use
`limits`. `where` is about the site, so it can't go with `property_id`.

## Groups, branded and anonymized queries

The figures of a site's [groups](groups.md), its branded searches and the searches Google anonymizes are
the same ones the app shows. The token has to be made by an owner or admin. Anyone's token can list page
groups, and keyword groups are left out for the rest.

All three take `source`, `start`, `end`, `compare` (`previous` or `last_year`), `country` and `device`
in the address, such as `/api/v1/sites/{id}/groups/figures?kind=query&compare=previous`. A field that
isn't one of them gets a 422 that names it.

| Address | Also takes | Gives |
| --- | --- | --- |
| `groups/figures` | `kind`: `page` (the default) or `query` for keyword groups | Each group's figures, and `count`, how many pages or searches are in it on any date |
| `branded` | `by`: `words` (the default) for the site's own brand words, or `google` | `branded`, `other`, and `neither` for what is on neither side |
| `anonymized-queries` | `of`: `clicks` (the default) or `impressions`, to order the pages by | `total`, `previous` and the 200 `pages` with the most anonymized |

**Read `notes` before using them.** They say which days are missing, what can't be compared and what
Google leaves out. What isn't known is null, with why in `why` or `problem`, and is never 0. When there
aren't enough days to compare with, nothing is put in their place. For what is in a group, or
a group over time, query with `where` set to it.

## Read internal links

These need a token made by an owner or admin. They are read only.

- `GET /sites/{site_id}/internal-links?show=none&page=1`: what to fix, as the
  [report](internal-links.md) says it. `show` is `none`, `few`, `broken`,
  `redirected`, `deep`, `words` or `most`.
- `GET /sites/{site_id}/page-links?address=…`: what links to a page and what it
  links to.
- `GET /sites/{site_id}/page-linkers?address=…`: pages that should link to it.

A value that is null is not known. It never means 0.

## Read indexing and Core Web Vitals

These give what the [Indexing](indexing.md) and [Core Web Vitals](web-vitals.md) screens show. They
read what Google last said and ask it nothing, so they use none of the day's checks. Someone starts
the checking, and checks chosen pages at once, in the app. The token has to be made by an owner or
admin.

| Field | What it takes |
| --- | --- |
| `status` | `indexed`, `not-indexed` or `unknown` |
| `reason` | One of Google's reasons, as given in `reasons` |
| `need` | `dropped`, `new-out`, `stale`, `sitemap-out`, `clicks-no-sitemap` or `other-address`, as counted in `needs` |
| `sitemap` | A sitemap's id, for the pages in it |
| `device` | `phone` (the default) or `desktop` |
| `state` | `passes`, `fails`, `unsure`, `none` (Google has no figures) or `unknown` (no answer yet) |
| `q` | Text in the page's address or title |
| `sort`, `direction` | `clicks` first, unless you choose. Pages with nothing to sort by come last |
| `limit`, `offset` | 100 rows at a time unless you choose, and up to 5,000 |

- A page is found by its full address. One that isn't among the site's pages gets a 404.
- **`null` is not known, never 0.** A page Google hasn't answered for is `unknown`: it isn't counted
  as not indexed, and one without Core Web Vitals isn't slow. `tried` and `error` say whether it was asked and why there was no answer.
- `notes` says in words what the figures leave out: pages without an answer, checking that is off or
  stuck, and how long a change can take to show.
- Dates in a page's `history` are when a change was noticed, which can be later than it happened.

## Read a site's alerts

`GET /api/v1/alerts` lists what has changed on your sites, for a token made by an owner or an admin:

```bash
curl -H "Authorization: Bearer oo_..." \
  "https://openoptimize.example.com/api/v1/alerts?site=SITE_ID&severity=look"
```

| Field | What it takes |
| --- | --- |
| `site` | One site's ID. Left out, every site's |
| `status` | `open` (the default), `resolved`, `dismissed` or `snoozed` |
| `severity` | `look` (Needs a look), `watch` (Watch) or `good` (Good news) |
| `check` | One check's, by the `check` name in an alert |
| `limit`, `offset` | Up to 200 at a time. Left out, 50 |

`GET /api/v1/alerts/{id}` adds the pages or searches behind one, its figure by day and how the check decides.

**Read `notes` before you take an empty list for good news.** It names the checks that are off, and those that can't answer yet and why. A figure of
`null` isn't known, which isn't 0. For a position, it can also mean it wasn't shown. A field that isn't in the table gets a 422 that names it.

Alerts can only be read here. Resolve them, and choose checks and where they go, [in the app](alerts.md). To be told of new ones, use a
[webhook](#alerts).
## Read the search reports

The app's [Reports](reports.md) can be run with a token made by an owner or admin. `GET /api/v1/sites/{id}/reports` lists each one's
`key` and settings. Then send what you want to change to `POST /api/v1/sites/{id}/reports/{key}`, or `{}` for the usual report:

```json
{
  "settings": { "impressions": 200 },
  "start": "2026-11-01",
  "end": "2026-11-28",
  "sort": "impressions",
  "limit": 100
}
```

| Field | What it takes |
| --- | --- |
| `settings` | By name. Those left out are the site's usual ones |
| `start`, `end` | Days, for a report whose `dates` is true. Left out, the newest 28 final days |
| `search` | Only rows with this in the search or address |
| `sort`, `descending` | A column's `key`, or `name` |
| `limit`, `offset` | Up to 1,000 rows at a time |
| `chart` | `true` to get the figures over time too, for a report whose `chart` is true |

The answer has the `headline`, the `columns` and the `rows`. Each row has the `page` to work on and says `why` it is there. Read `notes` first: they say what is
left out, which days are missing, and whether an import is still running or has a problem. A figure that is null isn't known, and is never 0. Dates even partly outside those stored get a 400 that says which
there are.

For rank tracking, only the app can add or remove the searches followed.

## Read what changed

Everything on the [Changes](changes.md) screen can be read, but not written.

| Ask | To have only |
| --- | --- |
| `kind` | These kinds of change: `note`, `send`, `update`, `page`, `test` or `move`. Repeat it for several. For `changes` |
| `start`, `end` | Changes in these days. For `changes` |
| `address` | What is about this page, by any address it had. For `changes`, `page-changes` and `moves`. `changes` also has what is about the whole site |
| `what` | Page changes to one thing, such as `title`, `text` or `redirect`. For `page-changes` |
| `page`, `page_size` | One page of a list, up to 200 at a time |

- `notes` says in words what to know before using an answer, such as that a site's
  pages aren't being read again. Read them first.
- An empty value and `null` are different. `null` is something that isn't known.
- For a test or an update, `state` is the answer: `up`, `down` or `none` for no clear change. Any other says why it can't tell,
  such as `early` or `few` clicks.
- A test gives a range, from `low` to `high`. `0.1` is a tenth more clicks than there would have been. Use both ends.

The tests' results and the updates come from Search Console figures, so they need a token made by someone who is an owner
or admin now.

## See what crawlers did

Once a site [sends its requests here](crawlers.md), ask which search engines and AI tools read it. The
token has to be made by an owner or admin. For the AI crawlers of November, beside the days before:

```text
GET /api/v1/sites/{id}/crawlers?start=2026-11-01&end=2026-11-30&kind=ai&compare=previous
```

| Address | What it gives |
| --- | --- |
| `/crawlers` | Requests by kind over time, each crawler with how many of its requests were checked, and the status codes given |
| `/crawlers/pages` | Pages asked for, with who asked, the last visit and the answer |
| `/crawlers/ai` | Every page in your sitemaps, and whether an AI crawler was given it (`read`), was blocked (`asked`) or never came (`never`), with its `visits` from AI tools |
| `/crawlers/not-visited` | Pages in your sitemaps no crawler asked for |
| `/crawlers/not-found` | Addresses that were never there, each with your closest page |
| `/crawlers/page` | Who asked for the page at `address`, and the newest single requests |

| Field | What it takes | Where |
| --- | --- | --- |
| `start`, `end` | Days in UTC. Left out, the 28 up to yesterday | All |
| `crawler` | One crawler, by an id from `known` | All but `page` |
| `kind` | `search`, `ai`, `ai-answers`, `ai-training`, `seo`, `preview` or `other` | All but `page` |
| `check` | `not_failed` (the default) leaves out requests shown to be someone else's. Or `verified`, `failed`, `all` | All but `page` |
| `compare` | `previous`, `last_year`, or two days as `2026-10-01_2026-10-31` | The summary, `pages`, `not-found` |
| `files` | `true` for pictures, scripts and the like too | The summary, `pages`, `not-found` |
| `q`, `limit`, `offset` | Words to look for, and up to 1,000 rows at a time | The lists |
| `sort`, `descending` | `requests`, `last`, `crawlers` or `address`. For `ai`: `reads`, `visits`, `last` or `address` | The lists but `not-visited` |
| `status` | `404`, `4` for all that start with it, or `errors` | `pages` |
| `step` | `read`, `asked` or `never` | `ai` |
| `visited` | `yes` for pages with visits from AI tools, `no` for those known to have had none, `unsure` for those none were found for in figures that aren't whole. Needs Google Analytics | `ai` |

**Read `notes` first.** They say in words what is left out. `missing` lists the days with no log data: what
crawlers did then isn't known, so figures for such days are null and not 0. A field that isn't for that address gets a
400 that names it.

## Compare several sites

These read what [All sites](overview.md#all-sites) shows, for web search. The token has to be made by an owner or admin, and it sees the groups that
person sees.

`GET /api/v1/all-sites?start=2026-11-01&end=2026-11-28&compare=last_year` gives each site's figures, how they changed, and `why` when a site can't be compared.

| Parameter | What it takes |
| --- | --- |
| `start`, `end` | Days. Leave both out for the newest 28 that at least half of the sites have |
| `compare` | `previous` (the default), `last_year` or `none` |
| `group` | Only the sites of one group, from `GET /api/v1/site-groups` |

Dates there are no figures for at all get a 400. When only part of them, or not the comparison you asked for, can be answered, `notes` says which dates you got.

With a `group` there is a `total`, which counts no page twice. `left_out` names the sites that aren't in it, and says why. **Don't add sites up yourself**, as
two can cover the same pages.

- **What needs attention** takes `group`. Each site is judged over its own newest 28 days, less what it lost at this time last year. Sites someone hides in the app are
  there too.
- **Across sites** also takes `what` (`searches`, `pages` or `competing`), `way` (`fell` or `rose`), `contains` and `page`. It gives 50 at a time, each with every site's part.
- **A move** takes `show` (`left` for the pages not across yet, the default, or `all`) and `page`. Clicks are null, not zero, where some days are unknown.

All but the lists come with `notes`, which say in words what the figures leave out.

## Read a report you built

`GET /api/v1/site-reports/{id}` gives what a [report](share-figures.md#build-a-report) says now, or said when its
figures were fixed, section by section. Each section has a `kind`, a `heading` and an `answer`:

- `totals` and `chart` have the figures for the dates in `now`, and for the dates compared with in `before`.
- Lists have `rows`, each with a `name`, `now` and `before`, and the `total` number of rows there are.
- `published` has `rows` with a `title`, `address` and `day`.
- `notes` has no answer. What was written is in `text`.

Read the answer's `notes` first: they say what its figures leave out. A figure that is `null` isn't known,
so don't count it as 0. When there are no figures for the dates, `period` is `null`.

The list of links says who each is for, whether it still opens and when it was last opened. It leaves out the
links' addresses, as anyone with one can open it, and who they are emailed to. Reports and links are made and
changed only in the app. All of this needs a token made by an owner or an admin.

## Use it from an AI agent (MCP)

OpenOptimize comes with an MCP server, so an AI agent such as Claude can list,
create, wait for, read and score briefs, read and save a draft with its slug,
excerpt, featured image and social sharing fields, link a draft to your other pages,
mark a draft done, send one to a connected
WordPress site, read alerts, answer questions from your Search Console figures, internal links,
indexing, Core Web Vitals and the crawlers that read your site, and say what changed on a site and
what it did, with a token. It is in
[`packages/mcp`](https://github.com/OpenOptimize/openoptimize/tree/main/packages/mcp)
and needs Node 22.18 or later. Use an HTTPS address. For local development,
HTTP works with `localhost`, `127.0.0.1` or `[::1]`. Add it to your agent's
MCP settings:

```json
{
  "mcpServers": {
    "openoptimize": {
      "command": "node",
      "args": ["/path/to/openoptimize/packages/mcp/src/index.ts"],
      "env": {
        "OPENOPTIMIZE_URL": "https://openoptimize.example.com",
        "OPENOPTIMIZE_TOKEN": "oo_..."
      }
    }
  }
}
```

The agent can then score a draft written in Markdown against a brief, and
see which terms are missing. Ask it to "link this draft to our other pages where it helps
the reader" and it reads the suggestions, picks the ones that make sense and adds them. With a site's Search Console imported, ask it things like:

- "What needs a look on our sites this week, and why?"
- "Which pages lost the most clicks compared with last year?"
- "What do people in New Zealand search for on mobile before landing on /pricing?"
- "Which searches are we just off the first page for?"
- "Read last month's report and tell me what changed since."
- "Who still has a link to this site, and when did they last open it?"
- "Run the low CTR report and suggest a better title for the first five pages."
- "What changed on our site before clicks fell in November?"
- "Did the new titles work?"
- "Which pages have broken links, and which has nothing linking to it?"
- "Which pages dropped out of Google this month, and why?"
- "Which of our most visited pages are slow on phones?"
- "How did each of our priority page groups do, compared with last month?"
- "Without searches for our brand, are we growing?"
- "Which of our sites needs a look first, and why?"
- "Which searches do two of this client's sites both show up for?"

With a site's requests sent here, ask it things like:

- "Which of our pages have AI crawlers never read?"
- "What do crawlers keep asking for that isn't there, and where should each go?"

It is told what the figures leave out, so that it can pass that on.

Next: [Export or delete a workspace](export-or-delete.md).
