---
title: People and accounts
description: Invite colleagues, clients and writers, choose what each can do, remove or restore someone, reset a password and change your own name and password.
---

**Settings → People** lists who can open this workspace and what each of them
can do. Only owners and admins have it.

## Roles

| Role | Can |
| --- | --- |
| **Owner** | Everything, in every workspace of the organization. There can be several. |
| **Admin** | Everything in every workspace, except changing, removing or resetting an owner, giving the owner role and deleting a workspace. |
| **Member** | Every brief in this workspace: make, change, share and delete them, and give briefs to guests. Not people, settings, tokens or webhooks. |
| **Viewer** | Reads every brief in this workspace. Changes nothing. |
| **Guest** | Reads and writes only the briefs given to them: the draft, the instructions and images. |

Owners and admins manage people, tokens, webhooks, settings and exports.
Viewers and guests don't see share links. Only owners and admins see the list
of people, in **Settings**, **People**. A guest's menu has **Briefs shared with me**
instead of the full list.

An organization always has at least one owner. The only owner can't be made
anything else, be removed or leave while anyone else is in it.

## Invite someone

You get a link and send it yourself. If your install has mail settings (see
[Sending links by email](#sending-links-by-email)), you can also have
OpenOptimize email it.

1. Open **Settings → People** and choose **Invite**.
2. Enter their email and choose a role. Only an owner can invite an owner.
3. Choose **Create invite link**, then copy the link and send it to them, or
   choose **Send by email**.

Someone new chooses a name and a password and joins. Someone whose email
already has a login is asked to sign in first, then accepts; their password
is not touched. The link works once and for 7 days. Until they join, they are
listed as **Invited, not joined yet**, and an owner or admin can choose
**Cancel invite**. Inviting the same email again replaces the earlier link.
An invite also stops working if the person who made it is removed or can no
longer invite.

Send the link over a channel you trust. Anyone who has it can join as that
person.

## Give a brief to a guest

Invite the person as a **Guest** first. Then open the brief, choose
**Share**, and select them under **Guests with a login**. Clear them to take
the brief away. They see only the briefs selected for them, in **Briefs shared with me**,
across every organization that has given them one.

A guest has a login of their own. To share a brief with a writer who has no
login, use a share link instead (see [Share a brief](share.md)).

## Change a role, remove or restore someone

An owner or admin changes a person's role in the list, or chooses
**Remove**. Removing someone takes away every workspace of the organization
at once, ends their access tokens and turns off their webhooks. If they are
in no other organization, they are signed out everywhere. Their briefs and
their name on them stay.

Removed people are listed under **Removed from the organization** for 90
days, in each workspace they had. Choose **Restore** to give them back the
role they had; their password still works. After 90 days they are deleted for good, or sooner if every
workspace they had is deleted. Only an owner can remove or restore an owner.

To leave an organization yourself, open **Account** and choose **Leave the
organization**. An owner or admin can restore you for 90 days.

## Reset someone's password

An owner or admin chooses **Reset password** beside the person, then **Make
reset link**, and sends them the link, or chooses **Send by email** when mail
is set up. It works once and for 24 hours. Their current password keeps
working until they use the link.

This works only for a login that belongs to this organization alone. Someone
who is also in another organization changes their own password, or whoever
runs the server makes a link with the command below.

Whoever makes the link sees it even when it is emailed, so they could use it
themselves. Give the owner and admin roles only to people you would trust with
that.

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

Next: [Usage and budget](usage.md).
