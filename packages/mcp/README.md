# @openoptimize/mcp

An [MCP](https://modelcontextprotocol.io) server for OpenOptimize. It lets an
AI agent (Claude Code, Claude Desktop or any other MCP client) list and build
briefs, score drafts, and read your Search Console figures, crawler activity and what changed on your sites through the public API, using an API token.

It talks to your OpenOptimize over HTTP and does no scoring itself: drafts are
scored on the server by `packages/scorer`, the same as in the editor.

## Setup

You need Node 22.18 or later (it runs the TypeScript directly, with no build
step), a checkout of this repository with `npm install` run at the root, and an
API token. A workspace owner makes tokens in OpenOptimize; a token starts with
`oo_` and is shown once.

Two settings, both required:

- `OPENOPTIMIZE_URL`: the address of your OpenOptimize, for example
  `http://localhost:8000`. No `/api` on the end.
- `OPENOPTIMIZE_TOKEN`: the token.

The server never prints or logs the token.

### Claude Code

```bash
claude mcp add openoptimize \
  --env OPENOPTIMIZE_URL=http://localhost:8000 \
  --env OPENOPTIMIZE_TOKEN=oo_your_token \
  -- node /path/to/openoptimize/packages/mcp/src/index.ts
```

### Claude Desktop, or any client with an `mcpServers` file

```json
{
  "mcpServers": {
    "openoptimize": {
      "command": "node",
      "args": ["/path/to/openoptimize/packages/mcp/src/index.ts"],
      "env": {
        "OPENOPTIMIZE_URL": "http://localhost:8000",
        "OPENOPTIMIZE_TOKEN": "oo_your_token"
      }
    }
  }
}
```

For Claude Desktop this goes in `claude_desktop_config.json`; restart it after
editing. Use the full path to `node` if the client cannot find it.

## Tools

| Tool | What it does |
| --- | --- |
| `list_briefs` | Lists briefs, newest first. Optional `q` (text in the keyword), `state` (`building`, `choosing`, `ready`, `failed`, `done`), `page`, `page_size` (up to 200). |
| `get_brief` | One brief by `id`: status, error, the terms with how many times to use each (by tier), the questions people ask, the word count to aim for, the draft's score with the `weights` it was made with (written out as plain numbers when not 65/10/25), and the facts AI answers repeat, each with the engines behind it and whether the writer marked it as covered or set it aside as not for this draft (not part of the content score), with any engine that gave no usable answer. While the brief is choosing it lists the pages found. The raw brief data is left out. |
| `create_brief` | Starts a brief for a `keyword`. Optional `country` (default `AU`), `language` (`en`), `device` (`desktop` or `mobile`), `also` (other keywords to cover) and `choose_pages` (stop after the search to pick the pages). This searches and fetches pages, which costs credits. |
| `choose_pages` | Picks the pages (`urls`, and `added` for addresses of your own) a brief is built from, for a brief that is choosing or to rebuild a ready one. |
| `cover_related_searches` | While a brief is choosing its pages, also covers some of its `related` searches (`also`), and keeps the pages picked so far (`urls`, optional). Each one is one more paid search. |
| `wait_for_brief` | Checks a brief every 5 seconds until it is ready, has failed or is waiting for pages, or until `timeout_seconds` (default 300) runs out. Sends progress to clients that ask for it. |
| `set_done` | Marks a brief's draft as done when the writing is finished (`done` true), or undoes it (`done` false). A `draft.done` webhook is sent. It never changes the score. |
| `get_draft` | Reads a brief's saved draft: the text as Tiptap JSON, the SEO title, meta description, slug, excerpt, featured image (with the image `first` comes to) and social sharing fields, the revision and the score. |
| `save_draft` | Saves a draft and its page fields, and scores it. Optional `doc` (Tiptap JSON), `seo_title`, `description`, `slug`, `excerpt`, `featured_mode` (`first`, `none` or `chosen`), `featured_image` (an upload id of the brief, with `chosen`), `featured_alt`, `social_title`, `social_description`, `social_image_mode` (`featured` or `chosen`) and `social_image` (an upload id, with `chosen`). A field left out is kept, so a call with only `slug` changes only the slug. `revision` refuses the save if someone changed the draft since. Only the text, SEO title and meta description are scored. |
| `get_links` | Lists the pages of the brief's site its saved draft could link to, with the reason, the words and the sentence for each. Optional `states`: `good`, `check`, `no_words`, `linked` and `skipped`. Left out, it lists `good` and `check` and counts the rest. |
| `add_link` | Links words already in the draft to one of those pages and saves it. Needs `address` and `revision`; optional `place`, from `get_links`, which a `check` page must have. The words and the score stay as they are. |
| `skip_link` | Stops suggesting a page for this draft, or brings it back with `skipped` false. |
| `score_draft` | Scores a draft against a ready brief (`id`), out of 100. Send the draft as `markdown` or as Tiptap JSON in `doc`, not both, with optional `seo_title` and `description`. Returns the score, the terms missing, short or over, failed checks and the next steps. Nothing is saved. |
| `get_ai_score` | Reads a saved draft's AI search score (`id`), out of 100, apart from the content score: the facts AI answers share that it covers or misses, lines that disagree with them, and checks to fix. It reads the last check made in the app and never starts one, so it costs nothing. |
| `list_wordpress_connections` | Lists the WordPress sites a draft can be sent to: id, name, address, time zone, whether it can be used now, and whether this token may publish live there. |
| `send_to_wordpress` | Sends a brief's saved draft (`id`) to a site (`connection_id`) and waits until it is there, or until `timeout_seconds` (default 300) runs out. The first send makes a post and later ones update it. If a first send finds a post there that the draft may be meant for, or the site can't be checked for one, it stops and gives the choices. Optional `status` (`draft`, `pending`, `future`, `publish`, `private`), `date` (for `future`, by the site's clock) and `post_type`. Anything that is or becomes live needs `live` true, and a connection that lets API tokens publish live; give `revision` with it, so nothing saved since goes live. If the post was changed in WordPress, nothing is written: the answer lists the choices, and a second call carries `overwrite` or `as_new`. |
| `list_sites` | Lists the workspace's sites: id, name, home page, and whether each has a Search Console property and crawler figures. |
| `get_search_console_data` | What is stored for a site (`site_id`): its properties, and for each kind of search the first and last day and every split that can be queried. |
| `query_search_console` | Clicks, impressions, CTR and average position for a site (`site_id`). Optional `dimensions` (`day`, `week`, `month`, `hour`, `page`, `query`, `country`, `device`, `appearance`, `brand`), `source` (default `web`), `start` and `end` (default the newest 28 final days), `compare` (`previous`, `last_year` or two dates), `filters`, `where` (conditions joined with and or or, which can name a group), `limits` on figures, `sort`, `descending`, `limit` (default 50, up to 5,000), `offset`, `property_id` (one property whole) and `newest` (days Google is still counting). Reads stored figures only, and starts with what they leave out. |
| `get_internal_links_report` | What to fix in a site's internal links (`site_id`). Optional `show` (`none`, `few`, `broken`, `redirected`, `deep`, `words`, `most`) and `page`. |
| `get_page_links` | One page's links (`site_id`, `address`): what links to it, what it links to, and the pages that should link to it, with the sentence. |
| `get_bing_data` | A site’s stored Bing figures (`site_id`): `what` is `totals` (default), `queries`, `pages`, `crawl`, `issues` or `links`, with optional `start`, `end`, `limit` and `offset`. Notes say what they leave out. |
| `get_analytics_data` | A site’s stored Google Analytics figures (`site_id`): `what` is `dates` (default), `channels`, `sources`, `ai`, `pages`, `countries`, `devices` or `events`. Narrow to one row with `only` and `value`, or to one `page`. Optional `start`, `end`, `compare` (`previous`, `last_year`), `q`, `sort`, `descending`, `limit` (default 100, up to 1,000) and `offset`. Starts with what the figures leave out. |
| `find_missing_pages` | Addresses people opened that a site has no page at (`site_id`), where they came from, which an AI tool likely made up, and the closest page. Optional `start`, `end`, `compare`, `q`, `limit` and `offset`. |
| `find_declining_pages` | Pages that lost clicks between two periods, worst first. Optional `min_clicks_lost`, `compare`, dates, `source`, `filters` and `limit`. |
| `find_search_opportunities` | Searches with an average position from 4 to 20 and at least 50 impressions, and the page shown for each. Optional `best_position`, `worst_position`, `min_impressions`, dates, `source`, `filters` and `limit`. |
| `list_reports` | The ready-made search reports of a site (`site_id`), as on the app's Reports screen, with the settings each takes. |
| `run_report` | Runs one of them (`site_id`, `report`): its headline, the searches or pages behind it with why each is there, how it was worked out and what it leaves out. Optional `settings`, `start` and `end`, `search`, `sort`, `descending`, `limit` (default 25, up to 1,000), `offset` and `chart`. It reads stored figures only. |
| `get_crawlers` | Which search engines, AI tools and others read a site (`site_id`), from its own server log: requests by kind over time, each crawler with how many of its requests were checked, and the answers given. Optional `start` and `end` (default the 28 days up to yesterday), `compare`, `kind`, `crawler`, `check` and `files`. |
| `list_crawled_pages` | One `list` of a site's pages: `pages` crawlers asked for, how far each gets with `ai` crawlers, those `not-visited`, or addresses `not-found` with the closest real page. Optional dates, `kind`, `crawler`, `check`, `q`, `limit` (default 50, up to 1,000) and `offset`, and where the list has them `compare`, `files`, `status`, `step`, `visited`, `sort` and `descending`. |
| `get_page_crawlers` | Who asked for one page (`address`), how often, when, and the newest single requests. Optional `start` and `end`. |
| `get_indexing` | How a site's pages (`site_id`) stand in Google's index: how many are indexed, not indexed and not known, Google's reasons, what needs attention, and each day's count. |
| `list_indexing_pages` | A site's pages with what Google last said of each. Optional `status` (`indexed`, `not-indexed`, `unknown`), `reason`, `need` (`dropped`, `new-out`, `stale`, `sitemap-out`, `clicks-no-sitemap`, `other-address`), `sitemap`, `q`, `sort`, `direction`, `limit` (default 50, up to 5,000) and `offset`. |
| `get_page_indexing` | Google's last answer for one page (`address`): why it is or isn't indexed, its canonical address, rich results and every change with its date. |
| `get_sitemaps` | The sitemaps Search Console knows of for a site, with errors, and how many of the pages in each are indexed. |
| `get_core_web_vitals` | LCP, INP, CLS and whether they pass, on phones and desktops, for a whole site or one page (`address`). For the site, also the pages and clicks that go to pages that pass. |
| `list_core_web_vitals` | A site's pages with theirs on one `device`. Optional `state` (`passes`, `fails`, `unsure`, `none`, `unknown`), `q`, `sort`, `direction`, `limit` and `offset`. |
| `list_site_groups` | A site's page groups and keyword groups (`site_id`): id, name, rules and whether each is a priority. |
| `get_group_figures` | How each group of a site did (`site_id`). Optional `kind` (`page`, the default, or `query` for keyword groups). Optional `source`, `start`, `end`, `compare` (`previous` or `last_year`), `country` and `device`. |
| `get_branded_searches` | Branded searches and the rest (`site_id`). Optional `by` (`words`, the default, for the site's own brand words, or `google`). Optional `source`, `start`, `end`, `compare` (`previous` or `last_year`), `country` and `device`. |
| `get_anonymized_queries` | How much of a site's search comes from searches Google doesn't name (`site_id`), in all and by page. Optional `of` (`clicks` or `impressions`). Optional `source`, `start`, `end`, `compare` (`previous` or `last_year`), `country` and `device`. |
| `list_alerts` | What changed on a site (`site_id`), or on every site, as the app's checks and your own alerts found it, with open ones most serious first. Optional `status` (default `open`), `severity` (`look`, `watch` or `good`), `check`, `limit` (default 25, up to 200) and `offset`. Starts with the checks that are off or can't answer yet. |
| `get_alert` | One alert (`id`): the pages or searches behind it with their figures, its figure by day, how the check decides and what the figures leave out. |
| `list_groups_of_sites` | Lists the groups of sites this token's maker sees: id, name, whether it is shared, and its sites. |
| `compare_sites` | Clicks, impressions, CTR and position of every site over the same dates, and how each changed. Optional `start` and `end` (default the newest 28 days), `compare` (`previous`, `last_year` or `none`) and `group`, which adds its total and names the sites that aren't in it. |
| `sites_needing_attention` | Sites whose figures stopped coming in, then those that lost many clicks beyond the season, worst first, with why. Optional `group`. |
| `changes_across_sites` | The searches or pages (`what`) whose clicks `fell` or `rose` (`way`) most over several sites, with each site's part, or with `what` `competing`, searches where the sites are in each other's way. Optional `contains`, dates, `compare`, `group` and `page`. |
| `check_site_move` | How a move to a new address went (`move_id`): clicks of both sites, and old pages that haven't come across. Optional `show` (`left` or `all`) and `page`. Without `move_id`, lists the moves. |
| `list_site_changes` | What changed on a site (`site_id`), newest first: notes, pages sent to WordPress, Google's updates, page changes, SEO tests and pages that moved. Optional `kinds`, `start`, `end`, `address`, `page` and `page_size`. |
| `list_page_changes` | What was different each time a page was read. Optional `address`, `what`, `page` and `page_size`. |
| `get_page_change` | What a page said before and after one of those (`change_id`). |
| `get_search_updates` | Google's search updates, and whether the site's clicks changed by more than they ordinarily do. |
| `list_seo_tests` | A site's SEO tests, and whether each can be read yet. |
| `get_seo_test` | What one found (`test_id`): a likely range for the effect on clicks, or why it can't tell. |
| `list_moved_pages` | Old addresses and the page each is now. Optional `address`, `page` and `page_size`. |
| `list_site_reports` | The reports built in the app on a site (`site_id`), and whether each keeps its figures or follows the dates. |
| `read_site_report` | What a report (`id`) says: its notes, figures and lists, with the dates it is compared with and what each section leaves out. |
| `list_shared_links` | The links that share a site (`site_id`): who each is for, whether it still opens, and when it was last opened. Never their addresses. |

Each tool answers with readable text and the same facts as structured JSON.
API errors come back as tool errors with the server's own message.
The tools for several sites, Search Console, internal links, indexing, Core Web Vitals, changes and crawlers refuse a field they don't know, and name it.

A long `wait_for_brief` can outlast a client's time limit for one tool call. If
yours gives up early, pass a shorter `timeout_seconds` and call it again.

### How Markdown is read

`score_draft` turns Markdown into the blocks the scorer reads (see
`src/markdown.ts`). It only decides what each line is; it never counts terms.

- `#`, `##`, `###` headings are H1, H2 and H3 (deeper headings count as H3).
- `- `, `* `, `+ `, `1. ` and `1) ` lines are list items; indented lines continue the item.
- `> ` lines are a quote.
- `![alt](src)` is an image, alone on a line or inside a paragraph.
- Fenced code and table cells are read as other text, not paragraphs.
- Everything else is a paragraph, with lines up to a blank line joined.

Links keep their text, and emphasis and code marks are removed. HTML is not
understood. For an exact match with the editor, send the Tiptap document as
`doc` instead.

## Development

```bash
npm run typecheck --workspace @openoptimize/mcp
npm test --workspace @openoptimize/mcp
```

The tests stub the API, so they need no server. To see the tools against a
running OpenOptimize with at least one ready brief (it creates nothing, so it
costs nothing):

```bash
OPENOPTIMIZE_URL=http://localhost:8000 OPENOPTIMIZE_TOKEN=oo_your_token \
  npm run transcript --workspace @openoptimize/mcp
```
