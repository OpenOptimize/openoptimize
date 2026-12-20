# WordPress fixtures

Recorded requests and responses from a throwaway WordPress, made for the
publishing spike (#260). What they show is written up in
`docs/decisions/0055-wordpress-write-paths.md`.
`backend/tests/test_wordpress_fixtures.py` replays them with no network.

## What's here

- `captured/<area>/<name>.json`: one exchange each, `request` and `response`,
  with a `note` saying what it shows. Areas: `connect`, `authorize`, `media`,
  `terms`, `posts`, `faults`, and `seo-<plugin>` for Yoast SEO (`yoast`), Rank
  Math (`rankmath`), All in One SEO (`aioseo`), SEOPress (`seopress`) and The
  SEO Framework (`tsf`). Each SEO area has a `summary.json` with the plugin
  version and which writes reached the page.
- `captured/blocks/markup.json`: the block markup for every node the draft can
  hold, written by hand and checked in the block editor (see below).
  `block-rules.json` records what WordPress's block registry allows inside a
  list item, a table cell and a quote.
- Files that aren't a single exchange say what they are in `kind`:
  `wp-cli` (asked of WordPress directly), `browser`, `summary` or
  `hand-written`. The replay test fails on any other file without a request
  and response.
- `capture/`: the scripts that made the recordings. Not product code.
- `compose.yaml`: the throwaway WordPress. It is a test service only and is not
  part of the app's `docker compose up` (see the decision record for why).

Long HTML bodies are cut short, and `<style>` and `<script>` blocks are
removed from them, so none of WordPress's own (GPL) code is committed.
Response headers are kept only where they matter.

## Placeholders

| Placeholder | Stands for |
|---|---|
| `{{SITE}}` | The site address. `tests/wordpress_fixtures.load()` swaps in `https://wp.example.test` |
| `{{SITE_URLENCODED}}` | The same, URL-encoded |
| `{{BASIC_AUTH}}` | The `Authorization: Basic` value |
| `{{APP_PASSWORD}}` | An application password |
| `{{LOGIN_PASSWORD}}` | A user's login password |
| `{{COOKIE}}` | Login cookies |
| `{{NONCE}}` | A WordPress nonce |

`test_no_fixture_holds_a_secret` fails if a real one gets through.

## Rebuilding

Needs Docker and Python 3. It runs WordPress on `127.0.0.1:8260` only, and
reaches nothing but wordpress.org for the plugins.

```bash
cd backend/tests/fixtures/wordpress
find captured -name '*.json' ! -path 'captured/blocks/*' -delete
bash capture/run-all.sh   # about 5 minutes
docker compose down -v    # when finished
```

Versions are pinned in `compose.yaml` and `capture/run-all.sh`: WordPress
7.2.0 on PHP 8.3, MariaDB 11.8, WP-CLI 3.0.1, Yoast SEO 29.1, Rank Math
1.0.285, All in One SEO 5.0.7, SEOPress 10.5.2, The SEO Framework 5.2.3.
`capture/yoast_versions.py` also installs older Yoast releases in turn.

The site's passwords (`spike-<role>-pw`) and application passwords exist only
in that container, which `down -v` deletes.

### The block editor check

The block markup can only be checked in a browser. After a rebuild, log in at
`http://localhost:8260/wp-login.php` as `editor` (password `spike-editor-pw`),
open the post "Every block the draft can hold" in the editor and run this in
the browser console:

```js
const all = [];
const walk = (bs) => bs.forEach((b) => { all.push([b.name, b.isValid]); walk(b.innerBlocks || []); });
walk(wp.data.select('core/block-editor').getBlocks());
({ count: all.length, invalid: all.filter((x) => !x[1]).length });
```

It should report 46 blocks and none invalid, as `captured/blocks/editor-check.json`
records. To check one entry of `markup.json`, run
`wp.blocks.serialize(wp.blocks.parse(markup)) === markup` in the same console.
