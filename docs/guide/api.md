---
title: API, webhooks and agents
description: Create briefs, read them and score drafts from your own scripts and AI agents, and be told when a brief is ready.
---

OpenOptimize has an API for scripts, content systems and AI agents. With it
you can create a brief, read its terms and status, list your briefs and score
a draft. Webhooks tell another system when a brief is ready, so it does not
have to keep asking.

Everything here works inside one workspace. A token or a webhook never sees
another workspace's briefs.

## Make an access token

Only an owner can make tokens. See [People and accounts](people.md).

1. Open **API and webhooks** in the menu.
2. Under **Access tokens**, choose **New token** and give it a name, such as
   the script or agent that will use it.
3. Copy the token. It starts with `oo_` and is shown only this once. If you
   lose it, revoke it and make another.

The list shows each token's name, the first few characters, who made it and
when it was last used. **Revoke** stops a token at once.

When someone is removed from the workspace, every token they made is revoked
too, so a script using one of them stops. Make a new token for it, made by
someone who is staying.

Treat a token like a password. Anyone who has it can read and create briefs in
your workspace, and creating a brief runs searches that
[cost money](install.md#what-searches-cost).

## Call the API

The API's address is shown at the top of **API and webhooks**. It is your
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
| List briefs, newest first | `GET /api/v1/briefs?q=&state=ready&page=1&page_size=50` |
| Create a brief | `POST /api/v1/briefs` with `{"keyword": "sourdough starter", "country": "AU"}` |
| Read a brief, its status and terms | `GET /api/v1/briefs/{id}` |
| Choose the pages a brief reads | `POST /api/v1/briefs/{id}/pages` with `{"urls": [...]}` |
| Score a draft | `POST /api/v1/briefs/{id}/score` |

A new brief starts as `queued`, then `building`. It ends as `ready` or
`failed`, or as `choosing` if you asked to choose the pages yourself
(`"choose_pages": true`), just as in the app.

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

The full description of every request and answer is in
[`openapi.json`](https://github.com/OpenOptimize/openoptimize/blob/main/docs/api/openapi.json),
and your install serves it at `/api/v1/openapi.json`. Errors come back as
`{"detail": "..."}` with a plain message.

## Get told when a brief is ready

1. Under **Webhooks**, choose **Add webhook**.
2. Enter the https address that should receive it, and pick the events:
   - **brief.ready**: the brief is built and can be scored against.
   - **brief.failed**: the build failed. A brief that was being rebuilt keeps
     what it had and says why in `error`.
   - **brief.choosing**: the search is done and the pages are waiting to be
     chosen.
3. Copy the signing secret. It starts with `whsec_` and is shown only this
   once.

**Send test** sends a `ping` event. The list under each webhook shows its
recent deliveries: the event, whether it arrived, the answer your receiver
gave and when it will be tried again.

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

Any answer from 200 to 299 counts as delivered. Anything else, or no answer
within 10 seconds, is tried again after 1 minute, 5 minutes, 30 minutes,
2 hours, 6 hours and 12 hours, then given up. Redirects are not followed.
**Turn off** stops a webhook; its deliveries stay in the list.

### Check the signature

Every delivery has an `OpenOptimize-Signature` header like
`t=1765941120,v1=5f2b…`. `v1` is an HMAC-SHA256, in hex, of the `t` value, a
full stop and the raw body, keyed with the signing secret. Check it before you
trust the body, and refuse old timestamps so a copied request cannot be sent
again. In Python:

```python
import hashlib, hmac, time

def verified(secret: str, header: str, body: bytes, tolerance: int = 300) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    expected = hmac.new(secret.encode(), parts["t"].encode() + b"." + body, hashlib.sha256).hexdigest()
    fresh = abs(time.time() - int(parts["t"])) <= tolerance
    return fresh and hmac.compare_digest(expected, parts["v1"])
```

The same delivery can arrive more than once. Use the `OpenOptimize-Delivery`
header, or `id` in the body, to do the work only once.

### Addresses inside your own network

A webhook must use https and a public address, so it cannot be pointed at the
server's own network. If your receiver is on the same network as
OpenOptimize, the person who runs the server can allow it by setting
`OPENOPTIMIZE_WEBHOOKS_ALLOW_PRIVATE=1`.

## Use it from an AI agent (MCP)

OpenOptimize comes with an MCP server, so an AI agent such as Claude can list,
create, wait for, read and score briefs with a token. It is in
[`packages/mcp`](https://github.com/OpenOptimize/openoptimize/tree/main/packages/mcp)
and needs Node 22.18 or later. Add it to your agent's MCP settings:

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
see which terms are missing.
