# 0214: Alerts go to email, Slack and webhooks, one message for all that is new

**Status:** accepted (2026-12-31). Builds on [0210](0210-alerts-engine.md), [0033](0033-public-api-and-webhooks.md) and [0020](0020-people-and-accounts.md).

## Decision

- **A place is one person's email, one Slack channel or one webhook,** for one site or all of them. Each has its own times and levels. Email goes only to people who can see alerts in the app.
- **What is news is noted when alerts are written,** in the same transaction: one that opens, comes back or gets serious enough, and one that is over. Turning a check off isn't news. What came
  and went before a message was due isn't told.
- **One message holds everything new.** Right away waits 2 minutes, so what several checks find comes together. Daily and weekly go at an hour on the person's own clock, and send nothing when there
  is nothing. An alert someone has dealt with by then is left out, and stays so if they open it again: they know of it.
- **Each place's row for an alert says what it has heard and what is still to be told.** It is marked before a message sets off and settled after. So an alert that ends while it is being sent is told as over
  next, and the end reaches a place that heard of it, whatever levels it gets by then.
- **News is kept until it was sent.** A failure is tried again with the same waits as webhooks. After the last try, or a refusal, it is kept and goes with the next news. A worker
  that stops between sending and noting it can send one message twice. That is better than losing it. Two workers never send to one place at once.
- **Slack takes an incoming webhook address.** Only Slack's own hosts are taken. The address is sealed with a label of its own, never shown again and never logged. It is sent through the guarded sender for
  webhooks. See Slack's docs on [incoming webhooks](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/), [escaping text](https://docs.slack.dev/messaging/formatting-message-text/)
  and [rate limits](https://docs.slack.dev/apis/web-api/rate-limits/).
  Slack makes a link of any whole web address in a message, so one in someone's search or title is parted by a character that isn't seen. No page is previewed. Whether Slack also links an address without `https://` isn't in its docs, and only a real channel can tell. Email is plain text, and what a mail app makes a link of is up to it.
- **Tests are counted:** 10 a minute for a workspace, a webhook's own test too, and 5 in 10 minutes to one person's email. Otherwise they could be used to flood someone. They are counted where sign-in
  tries are (0014), not on the place, so deleting it and adding it again changes nothing. The number of places has no limit.
- **Webhooks are those already set up,** sent as `alerts.changed`, signed and tried again as usual. A webhook may now have no events, to be used for alerts alone.
- **Nothing is sent once the person who saved a place, or gets its email, can no longer see alerts.** The place says so, and someone else can save it again or turn it off.
  A webhook's delivery that is already queued isn't sent either once its maker can't see alerts. Deleting the place doesn't stop one that is queued: turn the webhook off for that.
- **Sending has the alerts thread,** so it doesn't wait for a brief to be built. What is due at an hour is looked for every few minutes between other jobs, so it can come some minutes late.
- **Webhooks are sent by a worker thread of their own** (`WORKER_WEBHOOK_THREADS`), so a slow receiver never holds up a brief. Several slow ones can still hold up other webhooks, and a great many summaries can hold up alerts.
- **Testing a destination stops at a sign-in redirect.** The browser gives the request 20 seconds. If it takes longer, check the destination before retrying because the test may still arrive.
- **Every message links to where it is turned off.**

## Consequences

- Only a real Slack channel can prove what a message looks like there. Slack doesn't list the status code of each error, so any answer from 400 to 499 except 429 counts as a refusal. The host for
  government Slack follows from their docs, which don't give it in full.
