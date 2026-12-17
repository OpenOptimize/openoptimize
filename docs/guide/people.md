---
title: People and accounts
description: Invite colleagues, set who is an owner or a member, reset a password and change your own name and password.
---

Everyone in a workspace sees the same briefs. **People** in the sidebar lists
who is in it.

## Owners and members

- An **owner** can do everything, including invite people, change roles,
  remove people, make password reset links and change workspace settings.
- A **member** can do everything except manage people, API tokens, webhooks
  and workspace settings.

A workspace always has at least one owner. The last owner cannot be made a
member or removed.

![The People screen listing the workspace owner with a Member and Owner role toggle, an Invite button, and a pending invite under Invited, not joined yet with a Cancel invite button.](./images/people-list.webp)

## Invite someone

You get a link and send it yourself. If your install has mail settings (see
[Sending links by email](#sending-links-by-email)), you can also have
OpenOptimize email it.

1. Open **People** and choose **Invite**.
2. Enter their email and choose **Owner** or **Member**.
3. Choose **Make invite link**, then copy the link and send it to them, or
   choose **Send by email**.

![The Invite someone dialog with an Email field, Member and Owner role selector, and a Make invite link button.](./images/people-invite-dialog.webp)

Opening the link lets them choose a name and a password and join the
workspace. The link works once and for 7 days. Until they join, they are
listed as **Invited, not joined yet**, and an owner can choose **Cancel
invite**. Inviting the same email again replaces the earlier link.

Send the link over a channel you trust. Anyone who has it can join as that
person.

## Change a role or remove someone

An owner can change a person's role in the list, or choose **Remove**.
Removing someone signs them out everywhere at once. Their briefs stay.
Shared links they made keep working until someone ends them.

## Reset someone's password

An owner chooses **Reset password** beside the person, then **Make reset
link**, and sends them the link, or chooses **Send by email** when mail is set
up. It works once and for 24 hours. Their current password keeps working
until they use the link.

The owner sees the link even when it is emailed, so an owner who makes a reset
link for someone could use it themselves. Give the owner role only to people
you would trust with that.

If the only owner is locked out, make a reset link on the server:

```bash
docker compose exec web python manage.py reset_link you@example.com
```

## Sending links by email

Email is optional. Without mail settings nothing is sent, and **Send by email**
does not appear. To turn it on, add your mail server's details to `.env` and
restart:

```bash
OPENOPTIMIZE_MAIL_HOST=smtp.example.com
OPENOPTIMIZE_MAIL_PORT=587
OPENOPTIMIZE_MAIL_USER=briefs@example.com
OPENOPTIMIZE_MAIL_PASSWORD=your-mail-password
OPENOPTIMIZE_MAIL_TLS=starttls
OPENOPTIMIZE_MAIL_FROM=briefs@example.com
```

- `OPENOPTIMIZE_MAIL_HOST` and `OPENOPTIMIZE_MAIL_FROM` are needed. The rest
  depend on your mail server.
- `OPENOPTIMIZE_MAIL_TLS` is `starttls` (the default, usually port 587), `ssl`
  (usually port 465) or `off`. It is only checked when mail is set up.
- The password stays in `.env`. It is never shown or logged.

An email goes only to the address the invite or reset is for. It holds the
link, your name and the address of your install, and nothing about your
briefs. The address is the first entry in `DJANGO_CSRF_TRUSTED_ORIGINS`, or
the address you are using OpenOptimize at if that is empty.

If a send fails, you see a message saying so. Nothing is tried again on its
own: copy the link and send it yourself, or fix the settings and choose
**Send by email** again. The link is shown either way.

## Your own account

Open the account menu at the top right and choose **Account**.

- **Your name** is shown to other people in the workspace.
- **Change password** needs your current password. The new one must be at
  least 10 characters and not a common password. Changing it signs you out
  on every other browser and device.

## Signing in

After five wrong passwords for one email, or twenty from one address, within
15 minutes, sign-in asks you to wait. A session lasts 30 days.

Next: [API, webhooks and agents](api.md).
