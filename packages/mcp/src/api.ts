// A small client for the OpenOptimize public API (/api/v1). It holds the token
// and puts it in the Authorization header; nothing here ever prints it.

import type { Block } from './markdown.ts'

export type Config = { baseUrl: string; token: string }

export type LinksReport = {
  show: string
  columns: { key: string; label: string; help: string }[]
  rows: { page_id: string; address: string; title: string; values: Record<string, number | string | null>; why: string }[]
  total: number
  page: number
  pages_read: number
  pages_listed: number
  notes: string[]
}
export type PageLinks = {
  into: { address: string; title: string; words: string[]; in_text: boolean }[]
  out: { address: string; title: string; words: string[]; in_text: boolean; status: number | null; broken: boolean; redirected: boolean; final: string }[] | null
  read: number
  listed: number
}
export type PageLinkers = {
  state: 'no_site' | 'no_words' | 'not_listed' | 'ready'
  matches: { address: string; title: string; phrase: string; words: string; sentence: string; impressions: number | null }[]
  read: number
  listed: number
}

export type BriefStatus = 'queued' | 'building' | 'choosing' | 'ready' | 'failed'

/** A draft marked done: when, by whom, and whether it was edited after. Never part of the score. */
export type DoneOut = { at: string; by: string; edited_since: boolean }

export type Weights = { coverage: number; usage: number; structure: number }

export type BriefSummary = {
  id: string
  keyword: string
  title: string
  country: string
  language: string
  device: string
  status: BriefStatus
  progress: string
  error: string
  target: number | null
  score: number | null
  weights?: Weights | null
  words: number
  done?: DoneOut | null
  created: string
  updated: string
}

export type TermOut = {
  id: string
  term: string
  variants: string[]
  tier: string
  weight: number
  min: number
  max: number
}

// A fact at least two AI answers repeat, and whether the writer marked it as covered. Counts in the AI search score only.
// `ignored` was set aside as not for this draft; a server older than 1.7.0 does not send it.
export type FactOut = { id: string; text: string; sources: string[]; answers: number; ticked: boolean; ignored?: boolean }

/** A page a draft could link to. `place` and `places` are keys of the answer's `places`. */
export type LinkPage = {
  address: string
  title: string
  state: 'good' | 'check' | 'no_words' | 'linked' | 'skipped'
  terms: string[]
  competes: boolean
  place: string | null
  places: string[]
  phrase: string | null
  source: string | null
  impressions: number | null
}
export type LinkPlace = { words: string; sentence: string; block: string }
export type DraftLinks = {
  brief_id: string
  revision: number
  state: 'no_site' | 'no_brief' | 'unread' | 'ready'
  site: string | null
  read: number
  related: number
  pages: LinkPage[]
  places: Record<string, LinkPlace>
}
export type LinkAdded = { revision: number; score: number | null; words: number; address: string; place: LinkPlace }

type Original = { min: number; max?: number | null }
type OwnRange = { min: number; max: number; original: Original | null }
export type Targets = {
  words: { goal: number; original: Original } | null
  subheadings: OwnRange | null
  paragraphs: OwnRange | null
  images: OwnRange | null
}

export type Brief = BriefSummary & {
  also: string[]
  pages: string[]
  found: { url: string; title?: string; [key: string]: unknown }[]
  // Related searches the brief could also cover, while its pages are being chosen. An older server does not send it.
  related?: string[]
  terms: TermOut[]
  questions: string[]
  words_guide: { min: number; max: number; median: number } | null
  // Targets someone set in place of the ranking pages' own. Absent from older servers.
  targets?: Targets
  facts?: FactOut[]
  // Engines that gave no usable answer at the build. Absent from older servers.
  unanswered_engines?: string[]
  data: Record<string, unknown> | null
  slug?: string
  properties?: PageProperties | null
}

export type BriefList = { items: BriefSummary[]; total: number; page: number; page_size: number }

export type ScoreTerm = { id: string; term: string; count: number; status: string; min: number; max: number }
export type ScoreCheck = { id: string; label: string; fix: string; pass: boolean; gain: number }
export type ScoreAction = { id: string; text: string; detail: string; gain: number; termId?: string }

export type ScoreOut = {
  brief_id: string
  score: number
  scorer: string
  words: number
  coverage: number
  usage: number
  structure: number
  weights?: Weights
  terms: ScoreTerm[]
  checks: ScoreCheck[]
  actions: ScoreAction[]
}

/** The AI search score of a saved draft: apart from the content score, read from the last check made in the app. */
export type AiScoreOut = {
  brief_id: string
  score: number | null
  why: 'language' | 'no_facts' | 'few_facts' | 'unchecked' | null
  scorer: string
  weights: { coverage: number; opening: number; quotable: number }
  parts: { coverage: number | null; opening: number; quotable: number }
  checked_at: string | null
  model: string | null
  out_of_date: boolean
  points: { text: string; answers: number; answers_the_question: boolean; state: 'covered' | 'contradicted' | 'copied' | 'missing'; by: 'writer' | 'model' | null; gain: number; ignored?: boolean }[]
  checks: { id: string; name: string; found: string; fix: string; gain: number }[]
  warnings: { fact: string; quote: string }[]
  ranking_pages: { score: number; pages: number } | null
}

export type CreateBriefInput = {
  keyword: string
  country?: string
  language?: string
  device?: string
  also?: string[]
  choose_pages?: boolean
}

export type FeaturedImage = {
  mode: 'first' | 'none' | 'chosen'
  image: string | null
  alt: string
  /** What "first" or "chosen" comes to. Read-only. `id` is null for an image from another site. */
  resolved: { id: string | null; url: string; alt: string } | null
}

/** What a page says besides its title and description. Saved with the draft, never scored. */
export type PageProperties = { excerpt: string; featured: FeaturedImage; social?: SocialSharing }

/** What a shared link shows. Blank uses the SEO title and meta description. An older install has none. */
export type SocialSharing = {
  title: string
  description: string
  image: { mode: 'featured' | 'chosen'; image: string | null; resolved: FeaturedImage['resolved'] }
}

export type Draft = {
  doc: Record<string, unknown>
  seo_title: string
  description: string
  slug: string
  properties: PageProperties
  revision: number
  score: number | null
  words: number
  scorer: string
  updated: string
}

export type DraftInput = {
  doc: Record<string, unknown>
  revision: number
  seo_title?: string
  description?: string
  slug?: string
  properties?: { excerpt?: string; featured?: { mode?: FeaturedImage['mode']; image?: string; alt?: string }; social?: { title?: string; description?: string; image?: { mode?: SocialSharing['image']['mode']; image?: string } } }
}

export type DraftSaved = { revision: number; slug: string; properties: PageProperties; score: number | null; words: number; scorer: string }

export type ScoreInput = { doc?: unknown; blocks?: Block[]; seo_title?: string; description?: string }

export type ListBriefsInput = { q?: string; state?: string; page?: number; page_size?: number }

export type Connection = {
  id: string
  name: string
  site: { id: string; name: string } | null
  address: string
  seo_plugin: string
  suspended: boolean
  reason: string
  post_types: { type: string; name: string }[]
  time_zone: string
  can_publish_live: boolean
}

/** WordPress's own names: `future` is scheduled. */
export type PostStatus = 'draft' | 'pending' | 'future' | 'publish' | 'private'

export type PublicationSettingsInput = { post_type?: string; status?: PostStatus; date?: string }

export type SendInput = { settings?: PublicationSettingsInput; revision?: number; live?: boolean; overwrite?: string; as_new?: boolean }

export type Conflict = {
  why: 'changed' | 'unsure' | 'trashed' | 'deleted' | 'live' | 'exists' | 'unchecked'
  detail: string
  link: string
  keeps_versions: boolean
  /** The post that is there already, when `why` is `exists`. */
  found?: { id: number; type: string; title: string; status: string; slug: string; by: 'source' | 'near' | 'slug' } | null
  /** What updating the post would do: move its live address, change its status, and write over these. */
  moves?: { was: string; now: string } | null
  status_change?: { was: string; now: string } | null
  replaces?: string[]
  /** Each is the body to send again with. After `unchecked`, the one without `as_new` tries the same again. */
  choices: SendInput[]
}

export type SendAttempt = {
  id: string
  publication_id: string
  action: 'create' | 'update'
  status: 'sending' | 'sent' | 'failed' | 'conflict'
  post_status: string
  link: string
  error: string
  left_out: Record<string, unknown>
  created: string
  finished: string | null
}

export type Publication = {
  id: string
  brief_id: string
  connection_id: string
  settings: { post_type: string; status: string; date: string | null }
  sending: boolean
  progress: string
  conflict: Conflict | null
  post: { id: number; status: string; link: string; slug: string; date: string | null; sent_at: string | null } | null
  attempts: SendAttempt[]
}

export type MissingQuestion = { start?: string; end?: string; compare?: 'previous' | 'last_year'; q?: string; limit?: number; offset?: number }
export type AnalyticsQuestion = MissingQuestion & {
  what?: 'dates' | 'channels' | 'sources' | 'ai' | 'pages' | 'countries' | 'devices' | 'events'
  only?: 'channel' | 'source' | 'ai' | 'country' | 'device' | 'event'
  value?: string
  page?: string
  sort?: 'name' | 'sessions' | 'new_people' | 'engagement' | 'key_events' | 'revenue'
  descending?: boolean
}
/** Null is unknown, or not said of this split. */
export type VisitFigures = { sessions: number | null; new_people: number | null; engagement: number | null; time: number | null; key_events: number | null; revenue: number | null }
type Answered = { start: string; end: string; compared_with: { start: string; end: string } | null; total_rows: number; notes: string[] }
export type AnalyticsAnswer = Answered & { currency: string; total: VisitFigures; total_before: VisitFigures | null; rows: { name: string; now: VisitFigures; before: VisitFigures | null }[] }
export type MissingAnswer = Answered & {
  titles: string[]
  rows: { address: string; title: string; views: number; before: number | null; came_from: { source: string; views: number }[]; ai_tools: { source: string; views: number }[]; likely_made_up: boolean; was_a_page: boolean; closest_page: string | null }[]
}

/** Filters for a list. One with several values is sent once for each. */
type Asked = Record<string, string | number | string[] | undefined>

export type SiteSummary = { id: string; name: string; home: string; is_default: boolean; search_console: boolean; crawlers?: boolean }

/** What every answer about crawlers starts with. */
export type Dated = {
  start: string
  end: string
  compared_with: { start: string; end: string } | null
  missing: string[]
  notes: string[]
}

type CrawlerName = { id: string; name: string; kind: string }
type ByKind = Record<string, number> | null
type CrawlerPoint = { start: string; end: string; requests: ByKind; part: boolean }

export type Crawlers = {
  state: 'none' | 'waiting' | 'ready'
  first: string | null
  newest: string | null
  figures:
    | (Dated & {
        requests: ByKind
        previous: ByKind
        over_time: CrawlerPoint[]
        crawlers: (CrawlerName & {
          maker: string
          about: string
          requests: number
          previous: number | null
          errors: number
          pages: number
          last: string | null
          checks: { verified: number; failed: number; unknown: number }
        })[]
        statuses: { status: number; requests: number; previous: number | null; pages: number }[]
        known: CrawlerName[]
      })
    | null
}

export type CrawlerList = 'pages' | 'ai' | 'not-visited' | 'not-found'

/** A row of any of the lists. Each has only some of these. */
export type CrawledRow = {
  address: string
  title?: string
  in_sitemap?: boolean
  requests?: number
  previous?: number | null
  step?: 'read' | 'asked' | 'never' | 'unknown'
  reads?: number | null
  asks?: number | null
  crawlers?: CrawlerName[]
  crawler_count?: number
  last: string | null
  status?: number | null
  visits?: number | null
  closest?: { address: string; title: string } | null
}

export type CrawlerRows = Dated & {
  total_rows: number
  rows: CrawledRow[]
  all_pages?: number
  steps?: { read: number; asked: number; never: number } | null
  visits_state?: 'none' | 'absent' | 'partial' | 'whole'
}

export type CrawledPage = Dated & {
  address: string
  requests: number | null
  failed: number | null
  last_ever: string | null
  over_time: CrawlerPoint[]
  crawlers: (CrawlerName & { requests: number; last: string; status: number })[]
  latest: { at: string; crawler: string; check: 'verified' | 'failed' | 'unknown'; status: number }[]
}
export type BingQuestion = { what?: 'totals' | 'queries' | 'pages' | 'crawl' | 'issues' | 'links'; start?: string; end?: string; limit?: number; offset?: number }
export type BingRow = { name: string; clicks?: number | null; impressions?: number | null; ctr?: number | null; position?: number | null; crawled?: number | null; errors?: number | null; in_index?: number | null; links?: number | null; http_code?: number | null; issues?: string[] }
export type BingAnswer = { url: string; imported_at: string | null; start: string | null; end: string | null; total_rows: number; notes: string[]; rows: BingRow[] }
export type AlertFigure = { name: string; now: number | null; before: number | null; unit: string; better?: string }
export type AlertSummary = {
  id: string
  site: string
  site_name: string
  check: string
  check_title: string
  severity: 'look' | 'watch' | 'good'
  status: 'open' | 'resolved' | 'dismissed' | 'snoozed'
  title: string
  what: string
  figures: AlertFigure[]
  began: string | null
  since: string | null
  day: string | null
  created: string
  changed: string
  snoozed_until: string | null
  over: boolean
  behind: number
  url: string
}
export type AlertList = { total: number; counts: Record<string, number>; checked: string | null; alerts: AlertSummary[]; notes: string[] }
export type AlertDetail = AlertSummary & {
  items: { kind: 'page' | 'search' | 'other'; name: string; figures: AlertFigure[] }[]
  series: { name: string; unit: string; points: { day: string; value: number | null }[] } | null
  about: string
  notes: string[]
}
export type AlertQuestion = { site?: string; status?: AlertSummary['status']; severity?: AlertSummary['severity']; check?: string; limit?: number; offset?: number }


/** Sites side by side (decision 0227). `notes` says what the figures leave out, in words. */
export type SiteRef = { id: string; name: string }
export type GroupOfSites = SiteRef & { shared: boolean; sites: SiteRef[] }
type Days = { start: string | null; end: string | null; compared_with: { start: string; end: string } | null }
export type LeftOut = SiteRef & { why: string; said: string }
export type AllSites = Days & {
  sites: (SiteRef & { home: string; first: string | null; last: string | null; figures: SearchFigures | null; partial: boolean; why: string })[]
  total: { figures: SearchFigures | null; partial: boolean; counted: SiteRef[]; left_out: LeftOut[] } | null
  notes: string[]
}
export type SitesAttention = {
  stopped: { why: string; sites: SiteRef[] }[]
  falls: (SiteRef & {
    start: string
    end: string
    compared_with: { start: string; end: string }
    clicks_lost: number
    beyond_the_season: number
    lost_last_year_percent: number | null
    cause: 'shown' | 'clicked' | 'both'
    page: { address: string; clicks: number } | null
  })[]
  seasonal: SiteRef[]
  notes: string[]
}
type SitePart = SiteRef & { figures: SearchFigures }
export type AcrossSites = Days & {
  changed: { name: string; clicks: number; previous: number; change: number; sites: SitePart[] }[]
  competing: { query: string; country: string; clicks: number; impressions: number; sites: SitePart[] }[]
  total_rows: number
  page: number
  page_size: number
  counted: SiteRef[]
  left_out: LeftOut[]
  notes: string[]
}
export type SiteMove = { id: string; old: SiteRef; new: SiteRef; moved_on: string }
export type SiteMoveReport = SiteMove & {
  now: { start: string; end: string } | null
  before: { start: string; end: string } | null
  clicks_before: number | null
  clicks_old: number | null
  clicks_new: number | null
  change_last_year_percent: number | null
  pages_by_state: Record<string, number>
  pages: { old: string[]; new: string | null; matched_by: string; state: string; clicks_before: number; clicks_old_now: number | null; clicks_new_now: number | null }[]
  total_rows: number
  page: number
  page_size: number
  notes: string[]
}

type ReportSetting = {
  name: string
  label: string
  kind: 'number' | 'choice'
  default: number | string
  least: number | null
  most: number | null
  whole: boolean | null
  options: { value: string; label: string }[]
  help: string
}

/** A ready-made report on a site's Search Console figures, as on the app's Reports screen. */
export type ReportSummary = { key: string; title: string; about: string; dates: boolean; chart: boolean; settings: ReportSetting[] }

export type ReportQuestion = {
  settings?: Record<string, number | string>
  start?: string
  end?: string
  search?: string
  sort?: string
  descending?: boolean
  limit?: number
  offset?: number
  chart?: boolean
}

export type ReportColumn = { key: string; label: string; kind: 'count' | 'average' | 'change' | 'position' | 'percent' | 'text' | 'date'; help: string }

export type ReportRow = {
  name: string
  page: string
  values: Record<string, number | string | null>
  why: string
  led: { start: string; pages: string[]; led: (number | null)[] } | null
}

export type ReportChart =
  | { kind: 'stack'; title: string; parts: string[]; steps: { start: string; end: string; values: number[] | null; part: boolean }[] }
  | { kind: 'days'; title: string; start: string; values: (number | null)[] }

export type ReportAnswer = {
  report: string
  title: string
  settings: Record<string, number | string>
  start: string | null
  end: string | null
  compared_with: { start: string; end: string } | null
  over: string
  headline: { value: number | null; label: string; sentence: string }
  columns: ReportColumn[]
  rows_are: 'query' | 'page'
  total_rows: number
  sort: string
  descending: boolean
  rows: ReportRow[]
  how: string[]
  notes: string[]
  chart: ReportChart | null
}

export type SitePage = { address: string; title: string }
/** A page of a list, with what to know before using it. */
export type Listed<T> = { items: T[]; total: number; page: number; page_size: number; notes: string[] }
export type SiteChange = {
  kind: 'note' | 'send' | 'update' | 'page' | 'test' | 'move'
  id: string
  start: string
  end: string | null
  title: string
  whole_site: boolean
  pages: SitePage[]
  by: string
  brief: string | null
  score: number | null
}
/** What a page said. Null is what wasn't learned. */
export type PageSaid = {
  address: string
  blocked: boolean
  status: number | null
  redirect: string
  title: string | null
  description: string | null
  headings: [number, string][] | null
  words: number | null
  text: string | null
  links: [string, string][] | null
  canonical: string | null
  robots: string | null
}
export type PageChange = { id: string; page: SitePage; found: string; since: string | null; changed: Exclude<keyof PageSaid, 'words'>[]; words: number | null; words_before: number | null }
export type SiteUpdate = {
  id: string
  name: string
  link: string
  announced: string | null
  start: string | null
  end: string | null
  source: string
  state: 'announced' | 'running' | 'early' | 'missing' | 'few' | 'short' | 'up' | 'down' | 'none'
  ready: string | null
  clicks_before: number | null
  clicks_after: number | null
  change: number | null
  ordinary: { low: number; high: number; count: number } | null
  also: string[]
}
export type SeoTest = { id: string; name: string; changed: string; weeks: number; ready: string; over: boolean; pages: SitePage[]; by: string; brief: string | null; score: number | null; score_before: number | null }
type Weeks = { start: string; end: string }
type Numbers = { clicks: number; impressions: number; ctr: number | null; position: number | null }
type Beside = { page: SitePage; now: Numbers; before: Numbers }
export type SeoTestResult = {
  state: 'early' | 'missing' | 'few' | 'short' | 'alone' | 'gone' | 'up' | 'down' | 'none'
  before: Weeks
  after: Weeks
  low: number | null
  high: number | null
  similar_change: number | null
  pages: Beside[]
  similar: Beside[]
  updates: string[]
  changes: { day: string; page: SitePage }[]
  notes: string[]
}
export type MovedPage = { id: string; old: string; page: SitePage; how: 'redirect' | 'person'; day: string | null; by: string; apart: boolean }

export type SiteReportRow = { id: string; title: string; fixed: boolean; kept_at: string | null; updated: string }

type ReportNumbers = { clicks?: number | null; impressions?: number | null; ctr?: number | null; position?: number | null }
type Dates = { start: string; end: string }

/** A section's figures. Which of these it has depends on its kind. */
export type SiteReportAnswer = {
  now?: ReportNumbers | null
  before?: ReportNumbers | null
  rows?: { name?: string; title?: string; now?: ReportNumbers; before?: ReportNumbers | null; address?: string; day?: string; updated?: boolean }[]
  total?: number
  absent?: boolean
  notes: string[]
}

export type SiteReportSaid = {
  id: string
  title: string
  site: string
  home: string
  source: string
  country: string
  device: string
  period: Dates | null
  compared_with: Dates | null
  fixed: boolean
  kept_at: string | null
  filtered: boolean
  sections: { kind: string; heading: string; text: string; answer: SiteReportAnswer | null }[]
}

export type SharedLink = {
  id: string
  name: string
  report_id: string | null
  has_password: boolean
  open: boolean
  created: string
  ends: string | null
  last_used: string | null
}

/** What is stored of Search Console for a site: each kind of search, and the splits there are of it. */
export type SearchSources = {
  properties: { id: string; site_url: string; status: string; imported_at: string | null; counts_as_site: boolean }[]
  sources: {
    source: string
    name: string
    first: string
    last: string
    days: number
    splits: { dimensions: string[]; by_page: boolean; days: number; first: string | null; last: string | null }[]
  }[]
}

/** One condition, as the app's own filters write it. */
export type SearchCondition = { on: string; operator: string; value?: string | number; to?: number; values?: string[] }
type SearchInner = SearchCondition | { all: SearchCondition[] } | { any: SearchCondition[] }
export type SearchWhere = SearchInner[] | { all: SearchInner[] } | { any: SearchInner[] }

export type SearchQuestion = {
  source?: string
  start?: string
  end?: string
  compare?: 'previous' | 'last_year' | { start: string; end: string }
  dimensions?: string[]
  filters?: { dimension: string; operator?: string; values: string[] }[]
  where?: SearchWhere
  limits?: { metric: string; at_least?: number; at_most?: number }[]
  sort?: string
  descending?: boolean
  limit?: number
  offset?: number
  property_id?: string
  newest?: boolean
}

type SearchCounts = { clicks: number; impressions: number; ctr: number | null; position: number | null }
export type SearchFigures = SearchCounts & { previous: SearchCounts | null; change: { clicks: number; impressions: number; position: number | null } | null }
export type SearchRow = SearchFigures & Partial<Record<'day' | 'week' | 'month' | 'hour' | 'page' | 'query' | 'country' | 'device' | 'appearance' | 'brand', string>>

/** `partial` means the rows can add up to less than `whole`, the total. `notes` say why in words. */
export type SearchAnswer = {
  source: string
  start: string
  end: string
  compared_with: { start: string; end: string } | null
  final: boolean
  counted: 'property' | 'page'
  partial: boolean
  days: { held: number; missing: string[]; cut_short: string[]; last_final: string | null; still_changing: string[] }
  whole: (SearchFigures & { counted: 'property' | 'page'; partial: boolean }) | null
  matched: SearchFigures | null
  total_rows: number
  rows: SearchRow[]
  notes: string[]
}

/** What Google last said of a site's pages. `unknown` ones are in neither of the other counts. */
export type IndexStanding = {
  checking: boolean
  pages: number
  indexed: number
  not_indexed: number
  unknown: number
  round_days: number | null
  reasons: { reason: string; indexed: boolean; pages: number; meaning: string }[]
  needs: { need: string; pages: number | null; least: boolean }[]
  days: { day: string; pages: number; checked: number; indexed: number }[]
  notes: string[]
}
export type IndexingQuestion = { q?: string; status?: string; reason?: string; need?: string; sitemap?: string; sort?: string; direction?: string; limit?: number; offset?: number }
export type IndexedPage = {
  id: string
  address: string
  title: string
  status: 'indexed' | 'not-indexed' | 'unknown'
  reason: string
  clicks: number | null
  crawled: string | null
  checked: string | null
  tried: string | null
  error: '' | 'no-answer' | 'bad-address'
  changed: string | null
  google_address: string
  own_address: string
  dropped: string | null
  needs: string[]
}
export type IndexedPages = { total_rows: number; rows: IndexedPage[]; notes: string[] }
export type IndexedPageDetail = IndexedPage & {
  meaning: string
  robots: string
  indexing: string
  fetch: string
  crawled_as: string
  sitemaps: string[]
  linked_from: string[]
  rich: { type: string; items: number; issues: { message: string; error: boolean }[] }[]
  link: string
  history: { seen: string; address: string; status: string; reason: string; google_address: string; own_address: string; robots: string; indexing: string; fetch: string; rich: string }[]
  notes: string[]
}
export type Sitemaps = {
  checked: string | null
  sitemaps: {
    id: string
    address: string
    within: string | null
    index: boolean
    submitted: string | null
    downloaded: string | null
    warnings: number
    errors: number
    google_pages: number | null
    read: string | null
    holds: number | null
    error: string
    away: number | null
    indexed: number | null
    not_indexed: number | null
    unknown: number | null
  }[]
  notes: string[]
}

type VitalsState = 'passes' | 'fails' | 'unsure' | 'none' | 'unknown'
export type VitalsFigures = { state: VitalsState; lcp: number | null; inp: number | null; cls: number | null; ratings: { lcp: string; inp: string; cls: string } }
type VitalsWhole = VitalsFigures & {
  first_day: string | null
  last_day: string | null
  checked: string | null
  measured: string
  history: { day: string; lcp: number | null; inp: number | null; cls: number | null }[]
}
type VitalsDevice = VitalsWhole & { pages: Record<VitalsState, number>; clicks: Record<VitalsState, number> | null }
export type VitalsStanding = { checking: boolean; origin: string; pages: number; phone: VitalsDevice; desktop: VitalsDevice; notes: string[] }
export type VitalsQuestion = { device?: string; q?: string; state?: string; sort?: string; direction?: string; limit?: number; offset?: number }
export type VitalsPages = { device: string; total_rows: number; rows: (VitalsFigures & { id: string; address: string; title: string; clicks: number | null })[]; notes: string[] }
export type VitalsPage = { id: string; address: string; title: string; clicks: number | null; phone: VitalsWhole; desktop: VitalsWhole; notes: string[] }

export type SiteGroups = {
  groups: { id: string; kind: 'page' | 'query'; name: string; priority: boolean; rules: unknown; added: number; removed: number }[]
  notes: string[]
}

/** The dates and kind of search a report of a site is about. */
export type SearchPeriod = {
  source?: string
  start?: string
  end?: string
  compare?: 'previous' | 'last_year'
  country?: string
  device?: string
}

type SearchDated = { source: string; start: string; end: string; compared_with: { start: string; end: string } | null; notes: string[] }

/** `count` is of pages or searches in it, on any date. Without `figures`, `problem` says why. */
export type GroupFigures = SearchDated & {
  kind: 'page' | 'query'
  groups: { id: string; name: string; priority: boolean; count: number | null; figures: SearchFigures | null; problem: string }[]
}

/** Without `branded`, `why` says why there is no split. */
export type BrandSplit = SearchDated & {
  by: 'words' | 'google'
  branded: SearchFigures | null
  other: SearchFigures | null
  neither: { clicks: number; impressions: number } | null
  why: string
}

type AnonymizedSum = { clicks: number; impressions: number; anonymized_clicks: number; anonymized_impressions: number }

/** Without `total`, `why` says why it can't be measured. */
export type AnonymizedQueries = SearchDated & {
  counted: 'property' | 'page'
  total: AnonymizedSum | null
  previous: AnonymizedSum | null
  days_measured: number
  pages: (AnonymizedSum & { page: string })[]
  pages_total: number
  why: string
}

/** The API answered with an error. `detail` is the server's own plain message. */
export class ApiError extends Error {
  readonly status: number
  readonly detail: string
  constructor(status: number, detail: string) {
    super(`${detail} (HTTP ${status})`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

function asQuery(asked: Record<string, string | number | undefined>): string {
  const given = Object.entries(asked).flatMap(([name, value]) => (value === undefined ? [] : [[name, String(value)]]))
  return given.length ? `?${new URLSearchParams(given)}` : ''
}

export type Fetch = (input: string, init?: RequestInit) => Promise<Response>

/**
 * Reads OPENOPTIMIZE_URL and OPENOPTIMIZE_TOKEN. Returns the problems instead
 * of throwing so the entry point can print them and exit.
 */
export function readConfig(env: Record<string, string | undefined>): Config | { problems: string[] } {
  const problems: string[] = []
  const url = env.OPENOPTIMIZE_URL?.trim() ?? ''
  const token = env.OPENOPTIMIZE_TOKEN?.trim() ?? ''
  if (!url) problems.push('Set OPENOPTIMIZE_URL to your OpenOptimize address, for example http://localhost:8000.')
  let baseUrl = ''
  if (url) {
    try {
      baseUrl = checkedBaseUrl(url)
    } catch (error) {
      if (!(error instanceof Error)) throw error
      problems.push(error.message)
    }
  }
  if (!token) problems.push('Set OPENOPTIMIZE_TOKEN to an API token (it starts with oo_). A workspace owner can make one under API and webhooks.')
  if (problems.length) return { problems }
  return { baseUrl, token }
}

/** People paste the address with a trailing slash or with /api on the end; both mean the same site. */
export function normalizeBaseUrl(url: string): string {
  return url.replace(/\/+$/, '').replace(/\/api(\/v1)?$/, '')
}

function checkedBaseUrl(value: string): string {
  const url = URL.parse(value)
  if (!url || url.username || url.password || url.search || url.hash) {
    throw new Error('Set OPENOPTIMIZE_URL to a full OpenOptimize address.')
  }
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback)) {
    throw new Error('OPENOPTIMIZE_URL must use HTTPS, except on localhost.')
  }
  return normalizeBaseUrl(url.href)
}

/** The server's own message. One about the request's fields comes as a list, each with where it is. */
function detailOf(body: unknown): string {
  if (!body || typeof body !== 'object' || !('detail' in body)) return ''
  if (typeof body.detail === 'string') return body.detail
  if (!Array.isArray(body.detail)) return ''
  return body.detail
    .map((e: { loc?: unknown[]; msg?: unknown }) => {
      const at = (e.loc ?? []).filter((part) => part !== 'body' && part !== 'payload').join('.')
      return at ? `${at}: ${String(e.msg)}` : String(e.msg)
    })
    .join('; ')
}

const asked = (question: object) => new URLSearchParams(Object.entries(question).flatMap(([key, value]) => (value === undefined ? [] : [[key, String(value)]])))

function searchOf(asked: Record<string, unknown>): string {
  const given = Object.entries(asked).filter(([, value]) => value !== undefined)
  return given.length ? `?${new URLSearchParams(given.map(([key, value]) => [key, String(value)]))}` : ''
}

export class OpenOptimizeApi {
  readonly #baseUrl: string
  readonly #token: string
  readonly #fetch: Fetch

  constructor(config: Config, fetchImpl: Fetch = fetch) {
    this.#baseUrl = checkedBaseUrl(config.baseUrl)
    this.#token = config.token
    this.#fetch = fetchImpl
  }

  listBriefs(input: ListBriefsInput = {}): Promise<BriefList> {
    const params = new URLSearchParams()
    if (input.q) params.set('q', input.q)
    if (input.state) params.set('state', input.state)
    if (input.page !== undefined) params.set('page', String(input.page))
    if (input.page_size !== undefined) params.set('page_size', String(input.page_size))
    const query = params.toString()
    return this.#request('GET', `/briefs${query ? `?${query}` : ''}`)
  }

  getBrief(id: string): Promise<Brief> {
    return this.#request('GET', `/briefs/${encodeURIComponent(id)}`)
  }

  createBrief(input: CreateBriefInput): Promise<Brief> {
    return this.#request('POST', '/briefs', input)
  }

  choosePages(id: string, urls: string[], added?: string[]): Promise<Brief> {
    return this.#request('POST', `/briefs/${encodeURIComponent(id)}/pages`, { urls, ...(added && { added }) })
  }

  coverRelated(id: string, also: string[], urls?: string[]): Promise<Brief> {
    return this.#request('POST', `/briefs/${encodeURIComponent(id)}/also`, { also, ...(urls && { urls }) })
  }

  score(id: string, input: ScoreInput): Promise<ScoreOut> {
    return this.#request('POST', `/briefs/${encodeURIComponent(id)}/score`, input)
  }

  aiScore(id: string): Promise<AiScoreOut> {
    return this.#request('GET', `/briefs/${encodeURIComponent(id)}/ai-score`)
  }

  getDraft(id: string): Promise<Draft> {
    return this.#request('GET', `/briefs/${encodeURIComponent(id)}/draft`)
  }

  saveDraft(id: string, input: DraftInput): Promise<DraftSaved> {
    return this.#request('PUT', `/briefs/${encodeURIComponent(id)}/draft`, input)
  }

  getLinks(id: string): Promise<DraftLinks> {
    return this.#request('GET', `/briefs/${encodeURIComponent(id)}/links`)
  }

  addLink(id: string, link: { address: string; revision: number; place?: string }): Promise<LinkAdded> {
    return this.#request('POST', `/briefs/${encodeURIComponent(id)}/links`, link)
  }

  skipLink(id: string, address: string, skipped: boolean): Promise<{ skipped: string[] }> {
    return this.#request('PUT', `/briefs/${encodeURIComponent(id)}/links/skipped`, { address, skipped })
  }

  setDone(id: string, done: boolean): Promise<BriefSummary> {
    return this.#request('PUT', `/briefs/${encodeURIComponent(id)}/done`, { done })
  }

  listConnections(): Promise<Connection[]> {
    return this.#request('GET', '/connections')
  }

  send(briefId: string, connectionId: string, input: SendInput): Promise<SendAttempt> {
    return this.#request('POST', `/briefs/${encodeURIComponent(briefId)}/publications/${encodeURIComponent(connectionId)}/send`, input)
  }

  getPublication(id: string): Promise<Publication> {
    return this.#request('GET', `/publications/${encodeURIComponent(id)}`)
  }

  listSites(): Promise<SiteSummary[]> {
    return this.#request('GET', '/sites')
  }

  listSiteReports(siteId: string): Promise<SiteReportRow[]> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/site-reports`)
  }

  readSiteReport(id: string): Promise<SiteReportSaid> {
    return this.#request('GET', `/site-reports/${encodeURIComponent(id)}`)
  }

  listSharedLinks(siteId: string): Promise<SharedLink[]> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/links`)
  }

  groupsOfSites(): Promise<GroupOfSites[]> {
    return this.#request('GET', '/site-groups')
  }

  allSites(asked: Asked): Promise<AllSites> {
    return this.#request('GET', `/all-sites${asking(asked)}`)
  }

  sitesAttention(asked: Asked): Promise<SitesAttention> {
    return this.#request('GET', `/all-sites/attention${asking(asked)}`)
  }

  acrossSites(asked: Asked): Promise<AcrossSites> {
    return this.#request('GET', `/all-sites/across${asking(asked)}`)
  }

  siteMoves(): Promise<SiteMove[]> {
    return this.#request('GET', '/site-moves')
  }

  siteMove(id: string, asked: Asked): Promise<SiteMoveReport> {
    return this.#request('GET', `/site-moves/${encodeURIComponent(id)}${asking(asked)}`)
  }

  searchConsoleData(siteId: string): Promise<SearchSources> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/search-console`)
  }

  querySearchConsole(siteId: string, question: SearchQuestion): Promise<SearchAnswer> {
    return this.#request('POST', `/sites/${encodeURIComponent(siteId)}/search-console/query`, question)
  }

  analyticsData(siteId: string, question: AnalyticsQuestion): Promise<AnalyticsAnswer> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/analytics?${asked(question)}`)
  }

  missingPages(siteId: string, question: MissingQuestion): Promise<MissingAnswer> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/analytics/not-found?${asked(question)}`)
  }

  listReports(siteId: string): Promise<ReportSummary[]> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/reports`)
  }

  runReport(siteId: string, report: string, question: ReportQuestion): Promise<ReportAnswer> {
    return this.#request('POST', `/sites/${encodeURIComponent(siteId)}/reports/${encodeURIComponent(report)}`, question)
  }

  siteChanges(siteId: string, asked: Asked): Promise<Listed<SiteChange>> {
    return this.#ofSite(siteId, 'changes', asked)
  }

  pageChanges(siteId: string, asked: Asked): Promise<Listed<PageChange>> {
    return this.#ofSite(siteId, 'page-changes', asked)
  }

  pageChange(siteId: string, id: string): Promise<PageChange & { was: PageSaid; now: PageSaid }> {
    return this.#ofSite(siteId, `page-changes/${encodeURIComponent(id)}`)
  }

  searchUpdates(siteId: string): Promise<{ items: SiteUpdate[]; read: string | null; notes: string[] }> {
    return this.#ofSite(siteId, 'search-updates')
  }

  seoTests(siteId: string, asked: Asked): Promise<Listed<SeoTest>> {
    return this.#ofSite(siteId, 'seo-tests', asked)
  }

  seoTest(siteId: string, id: string): Promise<SeoTestResult> {
    return this.#ofSite(siteId, `seo-tests/${encodeURIComponent(id)}`)
  }

  moves(siteId: string, asked: Asked): Promise<Listed<MovedPage>> {
    return this.#ofSite(siteId, 'moves', asked)
  }

  #ofSite<T>(siteId: string, what: string, asked: Asked = {}): Promise<T> {
    const query = new URLSearchParams()
    for (const [name, value] of Object.entries(asked)) for (const one of Array.isArray(value) ? value : [value]) if (one !== undefined) query.append(name, String(one))
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/${what}${query.size ? `?${query}` : ''}`)
  }

  crawlers(siteId: string, asked: Record<string, unknown>): Promise<Crawlers> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/crawlers${searchOf(asked)}`)
  }

  crawledPages(siteId: string, list: CrawlerList, asked: Record<string, unknown>): Promise<CrawlerRows> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/crawlers/${list}${searchOf(asked)}`)
  }

  crawledPage(siteId: string, asked: Record<string, unknown>): Promise<CrawledPage> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/crawlers/page${searchOf(asked)}`)
  }

  linksReport(siteId: string, show?: string, page?: number): Promise<LinksReport> {
    const query = new URLSearchParams({ ...(show && { show }), ...(page && { page: String(page) }) })
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/internal-links?${query}`)
  }

  pageLinks(siteId: string, address: string): Promise<PageLinks> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/page-links?${new URLSearchParams({ address })}`)
  }

  pageLinkers(siteId: string, address: string): Promise<PageLinkers> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/page-linkers?${new URLSearchParams({ address })}`)
  }

  indexing(siteId: string): Promise<IndexStanding> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/indexing`)
  }

  indexingPages(siteId: string, asked: IndexingQuestion): Promise<IndexedPages> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/indexing/pages${asQuery(asked)}`)
  }

  pageIndexing(siteId: string, address: string): Promise<IndexedPageDetail> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/indexing/page${asQuery({ address })}`)
  }

  sitemaps(siteId: string): Promise<Sitemaps> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/indexing/sitemaps`)
  }

  webVitals(siteId: string): Promise<VitalsStanding> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/web-vitals`)
  }

  webVitalsPages(siteId: string, asked: VitalsQuestion): Promise<VitalsPages> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/web-vitals/pages${asQuery(asked)}`)
  }

  pageWebVitals(siteId: string, address: string): Promise<VitalsPage> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/web-vitals/page${asQuery({ address })}`)
  }

  siteGroups(siteId: string): Promise<SiteGroups> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/groups`)
  }

  groupFigures(siteId: string, asked: SearchPeriod & { kind?: string }): Promise<GroupFigures> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/groups/figures${asQuery(asked)}`)
  }

  brandSplit(siteId: string, asked: SearchPeriod & { by?: string }): Promise<BrandSplit> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/branded${asQuery(asked)}`)
  }

  anonymizedQueries(siteId: string, asked: SearchPeriod & { of?: string }): Promise<AnonymizedQueries> {
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/anonymized-queries${asQuery(asked)}`)
  }

  bingData(siteId: string, question: BingQuestion): Promise<BingAnswer> {
    const asked = new URLSearchParams(Object.entries(question).flatMap(([key, value]) => (value === undefined ? [] : [[key, String(value)]])))
    return this.#request('GET', `/sites/${encodeURIComponent(siteId)}/bing?${asked}`)
  }

  listAlerts(question: AlertQuestion): Promise<AlertList> {
    const asked = Object.entries(question).flatMap(([k, v]) => (v === undefined ? [] : [[k, String(v)]]))
    return this.#request('GET', `/alerts?${new URLSearchParams(asked)}`)
  }

  getAlert(id: string): Promise<AlertDetail> {
    return this.#request('GET', `/alerts/${encodeURIComponent(id)}`)
  }

  async #request<T>(method: 'GET' | 'POST' | 'PUT', path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Accept: 'application/json', Authorization: `Bearer ${this.#token}` }
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    let res: Response
    try {
      res = await this.#fetch(`${this.#baseUrl}/api/v1${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        redirect: 'error',
      })
    } catch (err) {
      // The cause can carry request details; the message alone is enough to act on.
      const why = err instanceof Error ? err.message : String(err)
      throw new Error(`Could not reach OpenOptimize at ${this.#baseUrl}: ${why}`)
    }
    const text = await res.text()
    let parsed: unknown = null
    if (text) {
      try {
        parsed = JSON.parse(text)
      } catch {
        parsed = null
      }
    }
    if (!res.ok) {
      throw new ApiError(res.status, detailOf(parsed) || res.statusText || 'The request failed.')
    }
    return parsed as T
  }
}

/** Only what was asked, as an empty one would be another question. */
function asking(asked: Asked): string {
  const said = Object.entries(asked).flatMap(([name, value]) => (value === undefined ? [] : [[name, String(value)]]))
  return said.length ? `?${new URLSearchParams(said)}` : ''
}
