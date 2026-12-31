# OpenOptimize for Google Docs

A Google Docs Editor Add-on sidebar that scores an open Google Doc locally
against an OpenOptimize brief using `@openoptimize/scorer`.

See [docs/decisions/0028-google-docs-addon.md](../../docs/decisions/0028-google-docs-addon.md)
for the architecture and security choices.

## Local preview

```bash
npm run dev --workspace @openoptimize/google-docs
```

Opens a simulated Google Doc beside the 300 px sidebar at
`http://localhost:5174`. In development (`DJANGO_DEBUG=1`), your local
OpenOptimize backend already allows requests from that origin to `/api/shared/*`.

## Build the add-on bundle

```bash
npm run build --workspace @openoptimize/google-docs
```

This writes three self-contained files into `packages/google-docs/dist/`:

- `sidebar.html` (all scripts and styles inlined)
- `Code.gs`
- `appsscript.json`

## Try it in a Google Doc (self-hosted or development)

1. Open a Google Doc and choose **Extensions → Apps Script**.
2. In Project Settings, select **Show "appsscript.json" manifest file in editor**.
3. Replace `Code.gs`, `appsscript.json`, and create an HTML file named
   `sidebar` (`sidebar.html`) using the files in `packages/google-docs/dist/`.
4. Reload the Google Doc and open **Extensions → OpenOptimize → Open brief sidebar**.
5. Paste a share link (`/s/<token>`) from your OpenOptimize install.

For production self-hosted installs, Google Docs connects directly from the
browser to your HTTPS OpenOptimize address. The backend already allows the Apps
Script sandbox origin (`https://n-<id>-0lu-script.googleusercontent.com`), so no
`OPENOPTIMIZE_ADDON_ORIGINS` setting is needed. To allow only your own copy of
the sidebar, set `OPENOPTIMIZE_ADDON_APPS_SCRIPT=false` and list its exact
origin in `OPENOPTIMIZE_ADDON_ORIGINS` (see `docs/decisions/0031`). Each Google
Doc's copy of the script has its own origin, so list one for each copy.

If the sidebar has to reach an install on `localhost` or a private network,
set `OPENOPTIMIZE_ADDON_PRIVATE_NETWORK=true`. Some browsers also ask you to
allow the page to reach your local network.

## Publishing to the Google Workspace Marketplace (maintainer)

1. Create a Google Cloud project for the add-on and link the Apps Script
   project to it.
2. Configure the OAuth consent screen with the two scopes in
   `appsscript/appsscript.json` (`documents.currentonly` and
   `script.container.ui`), plus links to the OpenOptimize privacy policy and
   terms.
3. Record a short demo video showing the sidebar reading the active document
   and submit OAuth verification + Workspace Marketplace listing review.
