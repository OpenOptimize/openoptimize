# 0214: Alerts go to email, Slack and webhooks, one message for all that is new

**Status:** accepted (2026-12-31). Builds on [0210](0210-alerts-engine.md), [0033](0033-public-api-and-webhooks.md) and [0020](0020-people-and-accounts.md).

## Decision

- **A place is one person's email, one Slack channel or one webhook,** for one site or all of them. Each has its own times and levels. Email goes only to people who can see alerts in the app.
- **What is news is noted when alerts are written,** in the same transaction: one that opens, comes back or gets serious enough, and one that is over. Turning a check off isn't news. What came
  and went before a message was due isn't told.
- **One message holds everything new.** Right away waits 2 minutes, so what several checks find comes together. Daily and weekly go at an hour on the person's own clock, and send nothing when there
  is nothing. An alert someone has dealt with by then is left out.
- **News is deleted only once it was sent.** A failure is tried again with the same waits as webhooks. After the last try, or a refusal, it is kept and goes with the next news. A worker
  that stops between sending and noting it can send one message twice. That is better than losing it.
- **Slack takes an incoming webhook address.** Only Slack's own hosts are taken. The address is sealed with a label of its own, never shown again and never logged. It is sent through the guarded sender for
  webhooks. See Slack's docs on [incoming webhooks](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/), [escaping text](https://docs.slack.dev/messaging/formatting-message-text/)
  and [rate limits](https://docs.slack.dev/apis/web-api/rate-limits/).
- **Webhooks are those already set up,** sent as `alerts.changed`, signed and tried again as usual. A webhook may now have no events, to be used for alerts alone.
- **Nothing is sent once the person who saved a place, or gets its email, can no longer see alerts.** The place says so, and someone else can save it again.
- **Every message links to where it is turned off.**

## Consequences

- Only a real Slack channel can prove what a message looks like there. Slack doesn't list the status code of each error, so any answer from 400 to 499 except 429 counts as a refusal. The host for
  government Slack follows from their docs, which don't give it in full.
