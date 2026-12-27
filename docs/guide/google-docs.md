---
title: Write in Google Docs
description: Score an open Google Doc beside the brief using a share link, and sync drafts back to OpenOptimize.
---

Writers who prefer Google Docs can keep the OpenOptimize score, target ranges
and outline in a sidebar beside their document. Scoring runs locally in the
browser using the same scorer as the web editor.

## What you need

- A [share link](share.md) (`/s/<token>`) for the brief. Writers need no
  OpenOptimize account.
- If the writer is outside your computer or local network, your OpenOptimize
  install must be served over `https://` first — see
  [Running it on a server](install.md#running-it-on-a-server).

## Add the sidebar to a Google Doc

Until the add-on is published in the Google Workspace Marketplace, install the
built files from `packages/google-docs/dist/` in the repository.

Build them first if you are working from source:

```bash
npm run build --workspace @openoptimize/google-docs
```

Then attach them to a Google Doc:

1. Open the Google Doc and choose **Extensions → Apps Script**.
2. Rename the Apps Script project from `Untitled project` to `OpenOptimize` so
   it appears under that name in the Google Docs menu.
3. Open **Project Settings** (the gear icon) and tick **Show "appsscript.json"
   manifest file in editor**.
4. In the **Editor** tab:
   - Replace `Code.gs` with `packages/google-docs/dist/Code.gs`.
   - Replace `appsscript.json` with `packages/google-docs/dist/appsscript.json`.
   - Choose **+** next to Files, select **HTML**, name it `sidebar` and paste
     `packages/google-docs/dist/sidebar.html`.
5. Save and reload the Google Doc.
6. Choose **Extensions → OpenOptimize → Open brief sidebar**.

When you update the sidebar, replace `Code.gs`, `appsscript.json` and
`sidebar` together, from the same build. The sidebar checks that `Code.gs`
comes from the same release and shows an error if not.

The first time you run the script in a document, Google shows an unverified app
prompt for that script. Choose **Advanced → Go to…** and allow access. If the
initial prompt from the Google Doc menu shows a Google `invalid_request` error,
return to the Apps Script editor, select `readDocument` in the toolbar, choose
**Run** and complete **Review permissions** there once, then reload the Doc.

### Sharing with freelance writers

You can set up the script once in a template Google Doc and share a copy with
each external writer (using any Google or Gmail account). When the writer opens
the sidebar from **Extensions → OpenOptimize → Open brief sidebar**, they grant
that one-time prompt for their own account and paste the share link you sent
them.

Your share link is saved per user (`UserProperties`), not inside the document,
so other people who open the same Google Doc never see your link.

## Connect a brief and write

1. Paste the share link (`https://.../s/<token>`) into the sidebar and choose
   **Connect brief**.
2. Write in Google Docs as normal. The sidebar re-reads the document every few
   seconds and updates the score, structure checks, **Do next** actions and term
   chips.
3. Choose **SEO title** to write the page's SEO title and meta description,
   with the length to aim for beside each. Briefs that check them score them
   as the web editor does. They are saved to OpenOptimize with the draft when
   you sync.
4. Choose **Explain** on the score or click any term chip to see the ranking
   pages' numbers.
5. Choose **Outline** to see searcher questions and competitor headings. Choose
   **+** beside any heading to insert it at your cursor as a subheading.

If the brief has instructions for the writer, the sidebar shows them at the top. It is
never scored.

### Docs with tabs

The sidebar scores the first tab that is not named **Brief**, whichever tab you
have open, and says which tab it scores. Keep instructions in a tab named
**Brief**: it is never scored or synced. Outline headings go into the scored
tab. A Doc whose only tab is **Brief** needs a tab for the article before it can
be scored. If you remove the article tab, the score clears until you add one.

Use the refresh icon to re-read the document at any time, or the moon/sun icon
to switch between light and dark themes.

## Sync back to OpenOptimize

- **Can write links** show **Sync to OpenOptimize** at the bottom of the
  sidebar. Choose it whenever you want to save the Google Doc's current draft
  back to OpenOptimize.
- Images stay inside Google Docs rather than being uploaded into OpenOptimize.
  They count towards your live score in the sidebar, and the sync message notes
  how many images remain in Google Docs.
- When you choose **Sync to OpenOptimize**, the sidebar reads the Google Doc
  again at that moment and sends exactly that. It never sends the copy it
  last read for the score, so text you deleted a moment ago is not sent. If
  it can't read the Doc, it saves nothing and says so. Try again.
- **View only links** score the Google Doc locally and omit the sync button.

### When OpenOptimize has a newer draft

If someone saved the draft in OpenOptimize since you connected or last
synced, your sync is not saved. The sidebar says **OpenOptimize has a newer
draft** and turns off **Sync to OpenOptimize** until you choose what to do:

- **View newer draft** shows the draft saved in OpenOptimize, with its SEO
  title and description. Copy anything you want to keep into your Google
  Doc.
- **Reload brief** fetches the brief and the newest draft again. It never
  changes your Google Doc, and it does not settle the conflict: Sync stays
  off.
- **Overwrite with this Doc** replaces the draft in OpenOptimize with your
  Google Doc as it is now. If someone saves again before you press it, the
  sidebar stops and shows the newer draft instead.

The first time a Doc connects to a brief that already has a draft, the
sidebar asks the same way, with **OpenOptimize already has a draft**, so a
draft written in OpenOptimize is never replaced without your say.

## Privacy and permissions

The add-on asks Google only for access to the active document
(`documents.currentonly`) and permission to show the sidebar
(`script.container.ui`). Your Google Doc text is scored in your browser and is
sent to your OpenOptimize install only when you choose **Sync to OpenOptimize**.

Next: [People and accounts](people.md).
