# 0043: Webhook signing secrets are sealed at rest

**Status:** accepted (2026-12-19). Supersedes the "stored as written" part of
[0033](0033-public-api-and-webhooks.md). Uses the method of
[0042](0042-share-link-tokens-sealed-at-rest.md).

## Context

Every webhook delivery is signed with the webhook's secret, so the server
must be able to read it again and it cannot be a one-way hash. It was stored
readable. A copy of the database, such as a leaked backup, therefore let its
holder sign `brief.ready` deliveries for any workspace's receivers. A receiver
that acts on them, by publishing a draft or pulling it into a CMS, takes them
as real. It was the last secret kept for the app to use again that the
database still held in plain text.

## Decision

- **The secret is stored sealed, never readable.** `Webhook.secret_sealed`
  holds it encrypted with the link key, with the same helpers as share links
  (`briefs.linktokens`: HKDF-SHA256 from `OPENOPTIMIZE_LINK_KEY`, else
  `DJANGO_SECRET_KEY`, then Fernet). No new key to keep and no new crypto. Webhook
  secrets use their own HKDF label, so a sealed webhook secret never opens as a
  share link token or the other way round.
- **A sealed secret belongs to its row.** The webhook's id is sealed inside
  it, so a sealed copy moved to another webhook, or a share link's sealed token
  put in its place, reads as unreadable instead of signing with another
  workspace's secret.
- **Each seal is different.** Fernet adds a random IV, so two webhooks with
  the same secret store different ciphertexts.
- **It is unsealed in one place.** `Webhook.secret` seals on write and
  unseals on read, and the only read is where a delivery is signed
  (`_claim` in `publicapi/webhooks.py`). The secret is still shown once, when
  the webhook is made, and never again.
- **The migration seals every existing secret** with the key the server has
  when it runs and drops the readable column. Deliveries keep verifying.
  Undoing it makes the secrets readable again, and refuses if one was sealed
  with a different key.
- **If the link key is lost or changed, webhooks have to be made again.**
  A secret sealed with an old key cannot be read, so nothing can sign for
  that webhook. Its deliveries fail at once, without retrying, with "The
  webhook's secret can't be read; make the webhook again." The server log
  notes it too, without the secret. Setting the old key back makes new
  deliveries work again, but a delivery that failed meanwhile is not sent
  again. This is a harder failure than share links, which still open,
  because a webhook cannot send without its secret.
- **The workspace export never holds it.** Webhooks are left out of the
  archive, and `secret_sealed` is on its list of fields that are never
  written, in case that changes.

## Consequences

- A database copy made after this upgrade cannot sign anything on its own. One
  made before it holds the secrets readable, and the update steps ask for such
  a copy. Someone with both the database and the link key can still read them,
  so keep backups of the key apart from backups of the database.
- Rotating the key is not covered: changing it means making webhooks again.
- Receivers check signatures as before. Nothing about the signature changes.
