---
title: Find and manage briefs
description: Search, filter and sort the briefs list, group briefs in folders and tags, and rename, duplicate or delete a brief.
---

**Briefs** in the menu lists every brief in your workspace, 50 to a page.
The cards at the top count your briefs, how many are at their target, how many
are with a writer and the average score. Each row shows a brief's status, writer, word
count and score.

![The Briefs list with cards for briefs, at target, with a writer and average score, status filters, folder, tag and sort menus, and one brief with its status, word count and score.](./images/briefs-list.webp)

## Find a brief

- **Search.** Type in the search box at the top of the app (⌘K or Ctrl+K). It matches a
  brief's keyword and its name.
- **Filter.** Choose **All**, **Building**, **Choose pages**, **Ready**,
  **Failed** or **Done**. A done brief is still under **All** and **Ready**.
- **Folder and tag.** Pick a folder, or **No folder**, and a tag from the two
  lists beside **Sort**. They work together with the search and the status
  filter, and the status counts follow them.
- **Sort.** Choose **Last edited**, **Created**, **Keyword** or **Score**
  under **Sort by**, and the arrow beside it to switch between ascending and
  descending. A brief with no score yet sorts last either way.

Each row shows the keyword, its folder and tags, its status, whether it is with
a writer, the word count, the score and when it was last edited.

## Mark a draft done

When the writing is finished, press **Mark as done** in the editor's header.
The header then shows **Done**, who marked it and when, and the brief's row
in the list shows a **Done** pill. Press the button again to undo it.

- Editing a done draft keeps it done, and the header adds "Edited since done".
  Undo it and mark it again to say the new version is finished.
- Anyone in the workspace who can edit the draft can mark it done or undo it.
  So can a writer with a share link that can edit the draft. A view-only link
  shows the status and no button.
- It is a label you set by hand. It never changes the score, and a draft
  below its target can still be marked done.
- The API and the MCP server can set it too, and a webhook can tell you when
  a draft is marked done. See [API, webhooks and agents](api.md).

## Group briefs in folders and tags

Use a **folder** for a client or a site, and **tags** for anything that cuts
across them, such as a campaign or a content type. A brief sits in one folder
and can carry several tags.

- **Make, rename or delete them.** Choose **Folders and tags** (the folder
  button beside the filters). Names are unique in your workspace.
- **File a brief.** Choose **Folder and tags** on a row, pick a folder and
  turn tags on or off, then **Save**. You can add a new folder or tag from
  there too. Filing a brief does not change its terms, its score or when it
  was last edited.
- **Deleting a folder or tag never deletes a brief.** Its briefs stay, out of
  the folder or without the tag.

Duplicating a brief keeps its folder and tags. Everyone in the workspace sees
the same folders and tags; another workspace never sees them. A workspace
export includes them.

## Rename

Choose **Rename** on a row and type a name. The name is only a label: the
keyword, the brief and the draft do not change, and search finds the brief by
either. Clear the name to go back to the keyword.

Use names to tell apart two briefs for the same keyword.

## Duplicate

Choose **Duplicate** on a brief that is ready. You get a copy with the same
brief, settings, folder and tags and an empty draft, named with "(copy)". It does not
search again, so it costs nothing. Shared links are not copied.

## Delete

Choose **Delete** on a row and confirm. The brief, its draft, its uploaded
images and its shared links are removed. This cannot be undone. Its images
stop loading everywhere they were pasted, including published pages that still
link to them, so let your publishing tool copy images in before you delete.

Next: [Write in the editor](write.md).
