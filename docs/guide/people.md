---
title: People and accounts
description: Invite colleagues, set who is an owner or a member, reset a password and change your own name and password.
---

Everyone in a workspace sees the same briefs. **People** in the sidebar lists
who is in it.

## Owners and members

- An **owner** can do everything, including invite people, change roles,
  remove people and make password reset links.
- A **member** can do everything except manage people.

A workspace always has at least one owner. The last owner cannot be made a
member or removed.

## Invite someone

OpenOptimize sends no email. You get a link and send it yourself.

1. Open **People** and choose **Invite**.
2. Enter their email and choose **Owner** or **Member**.
3. Choose **Make invite link**, copy the link and send it to them.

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
link**, and sends them the link. It works once and for 24 hours. Their
current password keeps working until they use the link.

Because there is no email, an owner who makes a reset link for someone could
use it themselves. Give the owner role only to people you would trust with
that.

If the only owner is locked out, make a reset link on the server:

```bash
docker compose exec web python manage.py reset_link you@example.com
```

## Your own account

Open the account menu at the top right and choose **Account**.

- **Your name** is shown to other people in the workspace.
- **Change password** needs your current password. The new one must be at
  least 10 characters and not a common password. Changing it signs you out
  on every other browser and device.

## Signing in

After five wrong passwords for one email, or twenty from one address, within
15 minutes, sign-in asks you to wait. A session lasts 30 days.

Next: [How the score works](score.md).
