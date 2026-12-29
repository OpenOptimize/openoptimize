---
title: Share a draft
description: Send a writer a link to a brief and its draft. They need no account.
---

A shared link opens one brief and its draft in the browser, or connects the
[Google Docs sidebar](google-docs.md). The person needs no account and sees
nothing else in your workspace. To send links to writers outside your own
computer or network, serve OpenOptimize over https first — see
[Running it on a server](install.md#running-it-on-a-server).

## Create a link

1. Open the brief and choose **Share**.
2. Under **Who is it for?**, enter a name so you can tell links apart.
3. Choose **Can write** or **View only**. With **Can write**, tick **Can also
   change the instructions** if the writer should be able to edit your
   instructions as well as the draft.
4. Choose **Create link**, then **Copy link** and send it.

You can make as many links as you like for one brief. The dialog lists them,
showing the access and whether each has been opened.

![The Share with a writer dialog with a Who is it for? field, Can write and View only options, a Can also change the instructions checkbox, and an active link with Copy link and End buttons.](./images/share-dialog.webp)

- **Can write.** The person can edit the draft, upload images and sees the
  score update.
- **View only.** The person can read the draft and the brief but not change
  it.

A person with a link sees the same brief and score. They cannot rebuild the
pages or leave terms out; only the brief's owner can.

## Instructions for the writer

**Instructions**, the first button under the scores, is where you tell the
writer what you want: the audience, the angle, an outline, links to include,
the tone and the deadline. It fills the brief panel; **Back** returns to the
scores. Write it in your own words; there are no fixed fields. It saves by
itself, like the draft.

It opens by itself the first time the brief panel is shown in a browser, so a
writer sees your instructions before the scores. If you change it later, the
button shows a dot until they open it again.

You can also send questions and headings there from the
[Outline](read-a-brief.md#outline).

![The Instructions open in the brief panel beside the draft, with a Back button, formatting controls, instructions for the writer and a Saved, not scored status.](./images/writers-brief.webp)

- It is **never scored and never part of the draft**. Copy draft, Markdown, HTML
  and Word carry the draft only.
- [Copy brief and Download brief](read-a-brief.md#copy-or-download-the-brief)
  carry it, with the rest of the brief.
- Everyone with a link sees it. It is read only unless the link was made with
  **Can also change the instructions**.
- **Duplicate** copies it to the new brief.

If you paste a draft that starts with a table headed "Brief", a bar above the
page offers to **Move to instructions**. Nothing moves until you choose it;
**Keep in draft** leaves the table where it is, scored like any other words.

## See and end links

**Shared links** in the sidebar lists every link across your workspace, with
who it is for, its access, when it was last opened and its status. Filter by
**All**, **Active** or **Ended**.

![The Shared links screen listing an active link for a brief, who it is shared with, its access level, last opened status, All, Active and Ended filters, and Copy link and End buttons.](./images/shared-links.webp)

Choose **End** to stop a link working. It works at once: a save already under
way finishes first, and nothing sent through the link after that is kept. A
link cannot be turned back on, so create a new one if you need it again. The
draft is kept either way. The draft's images stop loading through the link
too, including in anything the writer copied out of it.

Each link can make plenty of requests a minute for normal writing. Past that,
the writer is asked to wait a moment, and the editor tries the save again by
itself.

Anyone who has the link can open it, so send it only to the person it is
for. A link does not expire by itself: end it when the work is done. It keeps
working if the person who made it leaves the workspace.

Next: [Write in Google Docs](google-docs.md).
