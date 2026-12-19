# 0028: Google Docs sidebar add-on

**Status:** accepted (2026-12-16)

## Context

Many teams draft in Google Docs rather than in OpenOptimize's browser editor.
Writers still want the live score, next actions, term targets and outline
beside the document as they type, without exporting or pasting back and forth.

Any integration must keep one scorer (`packages/scorer`, unchanged) and work
with self-hosted installs as well as future hosted ones, without forcing
writers to create an account.

## Decision

- **A Google Docs Editor Add-on (`Apps Script` + `HtmlService` sidebar).**
  Google Workspace Add-ons built with CardService cannot render a custom React
  sidebar or run `packages/scorer` locally, and Chrome extensions exclude
  Safari and Firefox while having to work around Google Docs' canvas editor.
  An Editor Add-on uses `DocumentApp` to read the active document's headings,
  lists, tables and text directly, and renders the sidebar in `HtmlService`.

- **Minimal scopes, no server proxy for document text.** The Apps Script
  manifest asks only for `https://www.googleapis.com/auth/documents.currentonly`
  and `https://www.googleapis.com/auth/script.container.ui`. It does not ask
  for `script.external_request`. Live scoring runs in the sidebar using
  `@openoptimize/scorer`, so Google Doc text never leaves the browser unless the
  writer explicitly clicks **Sync to OpenOptimize**. Limiting scopes to the
  active document and avoiding continuous external transmission keeps data
  exposure small and avoids third-party CASA security audits on Marketplace
  review.

- **Connect by pasting a share link.** A writer connects a document by pasting
  any install's share link (`/s/<token>`). One URL carries both the install's
  origin and a revocable, per-brief credential (decision 0020), so no writer
  account or cookie is needed. The link is stored per document in Apps Script's
  `PropertiesService.getUserProperties()`, never in `DocumentProperties`, so a
  writable share token is not shared with other editors of the same Google Doc.

- **Targeted CORS on `/api/shared/*` only.** `SharedLinkCors` in
  `backend/config/middleware.py` allows `GET`, `PUT` and `OPTIONS` on
  `/api/shared/{token}` and `/api/shared/{token}/draft` from the Google Apps
  Script sandbox origin plus any origin listed in `OPENOPTIMIZE_ADDON_ORIGINS`.
  It never sets `Access-Control-Allow-Credentials`, and answers
  `Access-Control-Request-Private-Network: true` for allowed origins with
  `Access-Control-Allow-Private-Network: true`, only when
  the install opts in with `OPENOPTIMIZE_ADDON_PRIVATE_NETWORK` (off by
  default, see [0031](0031-shared-link-hardening.md)). Authenticated routes and upload routes never receive CORS headers.
  *The origin rule and its settings are in
  [0031](0031-shared-link-hardening.md)*, which narrowed the first version's
  `https://*.googleusercontent.com` and `https://*.usercontent.google.com`.

- **One conversion path (`DocSnapshot` to Tiptap `PMNode`).** `Code.gs` reads
  the active document into a compact JSON snapshot (title, paragraphs and
  headings 1–6, bullet and numbered list items with nesting, tables, horizontal
  rules, inline marks and image counts). `packages/google-docs` converts that
  snapshot into Tiptap `PMNode` so live scoring calls
  `score(brief, blocksFromDoc(doc))` unchanged. On explicit sync, the same
  converter writes Tiptap JSON to `PUT /api/shared/{token}/draft` with
  unhosted Google Docs images omitted so the web editor never shows broken
  image tags, noting how many images remain in Google Docs. Revision conflicts
  (`409`) present explicit Reload and Overwrite choices.

- **The article tab, never a "Brief" tab.** `Document.getBody()` reads the tab
  that is open, so a writer who clicked into another tab would have that tab
  scored. `Code.gs` reads the first top-level tab not named "Brief" (any case,
  outer spaces ignored) whichever tab is open, and inserts outline headings
  there, at the cursor only when that tab is open. A "Brief" tab and the tabs
  inside it are never scored or synced. A Doc with no other tab is refused
  with a message rather than scored empty, and so is a Doc that cannot list
  its tabs, since then the open tab could be the Brief. If the article tab is
  removed while the sidebar is open, the score clears and the message shows.
  This changed what `readDocument()` returns, so it raised the host version
  to 3: a sidebar refuses a `Code.gs` that reads whichever tab is open, and
  any read that does not say which tab it came from. The sidebar shows the writer's
  brief from OpenOptimize (decision 0030), not the Doc's "Brief" tab, which
  the writer can already see.

- **An acknowledged revision per Doc and link.** Each save carries the draft
  revision it replaces, and the server refuses a stale one. The sidebar sends
  the *acknowledged* revision: the last revision this Doc synced with this
  link. `Code.gs` keeps it in `UserProperties` under the Doc ID and a hash of
  the link, so it outlives closing the sidebar and holds no share token. Only
  a save records it, including a save that returns after the writer
  disconnected or changed link. A save cut off by closing the sidebar may
  never record its revision; the next connection then reports a newer draft
  and asks, which is safe if not ideal.

  The key starts `oo.ack.`. Releases before host version 2 also recorded a
  revision on connect, under `oo.revision.`; that may never have been synced,
  so it is not read. When the brief's revision is ahead of it, someone saved in
  OpenOptimize since, and the sidebar shows Reload and Overwrite instead of
  syncing.

  On a Doc's first connection to a link there is no acknowledged revision. If
  the brief has no draft yet, the sidebar adopts the brief's revision and the
  first Sync writes the Doc. If the draft has content, the sidebar treats it as
  a conflict: Sync stays off until the writer chooses Overwrite, so a draft
  written in the web editor is never replaced without asking.

- **Self-contained sidebar build.** `packages/google-docs` compiles with Vite as
  a single-file IIFE bundle (`dist/sidebar.html`) alongside `dist/Code.gs` and
  `dist/appsscript.json`, using the Inset design tokens without bundling large
  webfont files.

## Consequences

- Google Docs' sidebar is fixed at 300 px wide and Apps Script offers no
  keystroke event, so the sidebar is tailored for 300 px and polls
  `readDocument()` on a short interval while visible.
- Self-hosters can paste the built `dist/` files into any document's Apps Script
  project (or push with `clasp`) immediately, pointing at their own install.
  `Code.gs` and `sidebar.html` from the same release must be installed
  together. Both carry a host version (`hostVersion()` in `Code.gs`,
  `HOST_VERSION` in `src/host.ts`), bumped together whenever their contract
  changes. The sidebar checks it before any other call and refuses a
  mismatch, since an older `Code.gs` can have every function the sidebar
  calls and still answer differently.
- Publishing the official add-on to the Google Workspace Marketplace still
  requires the maintainer's Google Cloud project, OAuth consent verification,
  privacy policy and demo video.
