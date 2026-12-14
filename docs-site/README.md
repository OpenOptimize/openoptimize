# User guide site

The site for the guide in [`docs/guide/`](../docs/guide), built with
[Starlight](https://starlight.astro.build). It is separate from the npm
workspaces, so install it here. See
[decision 0019](../docs/decisions/0019-user-guide-site.md).

```bash
cd docs-site
npm ci
npm run dev      # http://localhost:4321/openoptimize/
npm run build    # fails on a broken link
```

Write pages in `docs/guide/`, not here. A page needs `title` and `description`
in its front matter and must be listed in the sidebar in `astro.config.mjs`.
Link to another page with a relative link such as `install.md`.
