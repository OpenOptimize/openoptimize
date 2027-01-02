import type { LinkSource } from '@openoptimize/scorer'
import type { AiPageParts, AiTick, AiWeights, Brief, Weights } from '@openoptimize/scorer'
import type { JSONContent } from '@tiptap/react'
import type { Field } from './filters'

export type ScoreSplit = { coverage: number; usage: number; structure: number }
export type WorkspaceSettings = { can_manage: boolean; score_split: ScoreSplit; default_score_split: ScoreSplit; ai_score_split: AiWeights; default_ai_score_split: AiWeights }
/** A draft's last AI check: each fact's label by its text, and the revision it read. Null before the first. */
export type AiCheck = { ticks: Record<string, AiTick>; model: string; revision: number; at: string }
export type AiPage = AiPageParts & { url: string }

/** A website the workspace writes for (decision 0053): the parts of the web it covers and the
 * countries and languages it is written for. Never a permission boundary. */
export type SiteScope = { host: string; path: string; kind: 'include' | 'exclude' }
export type SiteMarket = { country: string; language: string; is_primary: boolean }
export type Site = {
  id: string
  name: string
  home: string
  is_default: boolean
  scopes: SiteScope[]
  markets: SiteMarket[]
  sitemaps: string[]
  pages: string[]
  respect_robots: boolean
  rate: number
  include: string[]
  exclude: string[]
  briefs: number
  created: string
  page_count: number
  read_cost_max: number
  find_status: 'idle' | 'queued' | 'finding' | 'done' | 'failed'
  find_error: string
  find_problems: string[]
  found_at: string | null
  /** Reading its pages and profiling them: where the last run stands and what it found. */
  index_status: 'idle' | 'queued' | 'finding' | 'done' | 'failed'
  index_error: string
  index_total: number
  index_read: number
  index_failed: number
  index_excluded: number
  index_refused: number
  index_cost: number
  indexed_at: string | null
  /** The end page titles share, left off when a title names a page. Found unless set. */
  title_suffix: string
  title_suffix_set: boolean
  limits: SiteLimits
}
/** What counts as worth working on, for Opportunities (decision 0114). */
export type SiteLimits = {
  losing_percent: number
  losing_share: number
  losing_least: number
  losing_most: number
  close_from: number
  close_to: number
  close_impressions: number
}
export type Sites = { can_manage: boolean; sites: Site[] }
export type GoogleLevel = 'organisation' | 'workspace'
export type GoogleProduct = 'search_console' | 'analytics'
/** A connected Google account, without anything secret (decisions 0070 and 0140). */
export type GoogleAccount = {
  id: string
  product: GoogleProduct
  level: GoogleLevel
  /** Empty for one connected before OpenOptimize asked for it. */
  email: string
  connected: string
  connected_by: string
  problem: '' | 'reconnect' | 'keys'
  checked: string | null
  /** Names this very connection, so disconnecting never ends one made since. */
  revision: string
}
export type GoogleStatus = {
  configured: boolean
  redirect_uri: string
  organisation_name: string
  accounts: GoogleAccount[]
}
/** What disconnecting an account would do. `stays`: something else here may use it, so Google isn't told. */
export type GoogleAfter = {
  stays: boolean
  /** `taken_by`: null when no account is left, empty when its address isn't known. `sure`: Google said just now that it can. */
  properties: { name: string; taken_by: string | null; sure: boolean }[]
}
/** One of Google's APIs the install's Google project needs. `on` is null when Google didn't say. */
export type GoogleApi = { name: string; about: string; on: boolean | null; link: string }
/** An account Google couldn't be asked through. */
export type GoogleProblem = { email: string; problem: 'reconnect' | 'keys' | 'api-off' | 'unreachable'; apis?: GoogleApi[] }
/** A Search Console property a site takes figures from, and how its import stands (decision 0071). */
/** One kind of the figures besides web pages and searches (decision 0081). */
export type SearchPart = {
  source: 'web' | 'web-ai' | 'multimodal' | 'multimodal-ai' | 'image' | 'video' | 'news' | 'discover' | 'discover-ai' | 'google-news'
  /** `total` has every day the source has. Empty when Google wouldn't say which those are. */
  kind: '' | 'total' | 'property' | 'own-query' | 'own-query-device' | 'page-total' | 'page' | 'query' | 'query-device' | 'appearance'
    | 'query-split' | 'own-query-split' | 'appearance-total' | 'appearance-split' | 'appearance-query' | 'brand' | 'brand-page' | 'brand-query' | 'hour' | 'hour-page'
  days: number
  /** How many it would have if none were missing: Google gives some kinds for fewer days. */
  of: number
  first: string | null
  last: string | null
  capped: number
  /** On how many days its pages add up to far less than Google's own total. */
  short: number
  /** Why Google gave none when last asked. */
  why: '' | 'refused' | 'no-answer'
}
export type SearchProperty = {
  id: string
  site_url: string
  status: 'idle' | 'queued' | 'importing' | 'waiting' | 'done' | 'stopped' | 'failed'
  error: string
  /** Web search comes first, then everything else. */
  stage: '' | 'web' | 'rest'
  parts: SearchPart[]
  /** Whether new days come in by themselves, when that is next looked at, and how many other sites share that (decision 0082). */
  automatic: boolean
  /** Whether what is under way is the automatic import: Import takes over from it. */
  by_itself: boolean
  next_due: string | null
  shared: number
  days_total: number
  days_done: number
  waiting_until: string | null
  final_until: string | null
  imported_at: string | null
  /** What is held: how many days, the first and last, and how many Google cut short. */
  days: number
  first: string | null
  last: string | null
  capped: number
  /** On how many its pages add up to far less than Google's own total, and how many were imported a way that leaves out rare searches (decision 0088). */
  short: number
  partial: number
  /** The newest days of web search, which Google can still change (decision 0085). In none of the counts above. */
  provisional: { first: string; last: string } | null
  /** Every day with figures of any kind, which is what deleting would lose. */
  history: SearchHistory | null
}
/** `parts` counts each kind of each day, so a deletion can tell that nothing came in since. */
export type SearchHistory = { days: number; first: string; last: string; parts: number }
/** What is held for a property no site uses (decision 0086). `name` is what to type to delete it. */
export type KeptHistory = SearchHistory & { id: string; site_url: string; name: string; deleting: boolean }
/** What is keeping figures from coming in for one of a site's properties. */
export type SearchWarning = { site_id: string; site_url: string; message: string; imported_at: string | null; under_way: boolean
  next_due: string | null }
/** `joining`: new figures are still to be matched to pages. `refreshing`: provisional ones are about to come. */
export type SiteSearchConsole = { connected: boolean; joining: boolean; refreshing: boolean; kept: boolean; properties: SearchProperty[] }
/** A site's clicks and impressions over the last 28 days held, nothing before a first import (decision 0072). */
export type SearchFigures = { first: string | null; last: string | null; clicks: number; impressions: number }
export type UnmatchedAddresses = {
  total: number
  /** Addresses in the site's properties but outside its scopes, only counted. */
  outside: number
  rows: { address: string; clicks: number; impressions: number; position: number; why: 'not-a-page' | 'left-out' | 'leads-elsewhere' | 'not-yet' | 'no-clicks' }[]
}
export type SearchProperties = {
  properties: { site_url: string; covers: boolean; history: SearchHistory | null }[]
  problems: GoogleProblem[]
}
/** Every property the workspace can read or uses, and the sites that use each. */
export type WorkspaceProperties = {
  properties: { site_url: string; readable: boolean; sites: { id: string; name: string }[] }[]
  problems: GoogleProblem[]
}
/** One way Google Analytics figures are split, and on how many of its days Google gave less than all of
 * it (decision 0141). `revenue_hidden`: days whose revenue the account wasn't allowed to see. */
export type AnalyticsPart = {
  kind: 'total' | 'host' | 'landing' | 'landing-channel' | 'landing-source' | 'landing-country' | 'landing-device' | 'page' | 'event'
  days: number
  first: string | null
  last: string | null
  sampled: number
  held_back: number
  rolled_up: number
  revenue_hidden: number
  why: '' | 'refused' | 'no-answer'
}
/** A Google Analytics property a site takes figures from, and how its import stands. */
export type AnalyticsProperty = {
  id: string
  number: string
  name: string
  /** Its days are days in this time zone. Empty until it is first read. */
  zone: string
  currency: string
  status: 'idle' | 'queued' | 'importing' | 'waiting' | 'done' | 'failed' | 'stopped'
  error: string
  days_total: number
  days_done: number
  waiting_until: string | null
  imported_at: string | null
  by_itself: boolean
  /** Whether it is read again by itself, and when that is next. */
  automatic: boolean
  next_due: string | null
  shared: number
  /** The first day Google has anything for. */
  since: string | null
  history: SearchHistory | null
  parts: AnalyticsPart[]
}
/** `kept`: there is history no site uses, which can be chosen without asking Google. */
export type SiteAnalytics = { connected: boolean; kept: boolean; properties: AnalyticsProperty[] }
/** What is held for a Google Analytics property no site uses. `name` is what to type to delete it. */
export type KeptAnalytics = SearchHistory & { id: string; number: string; name: string; deleting: boolean }
/** What is wrong with the figures of one of a site's properties. `stops`: no new ones come in. */
export type AnalyticsWarning = { site_id: string; number: string; name: string; message: string; stops: boolean; imported_at: string | null; under_way: boolean; next_due: string | null }
export type AnalyticsAvailable = {
  properties: { number: string; name: string; in_account: string; history: SearchHistory | null }[]
  problems: GoogleProblem[]
}
export type WorkspaceAnalytics = {
  properties: { number: string; name: string; in_account: string; readable: boolean; sites: { id: string; name: string }[] }[]
  problems: GoogleProblem[]
}
/** Visits over the newest 28 days held. `nowhere`: visits Google names no page for, in no other figure. */
export type AnalyticsSummary = { first: string | null; last: string | null; sessions: number; nowhere: number; missing: number }
/** What a property says about a site made from it, and a site for each country folder it has. */
export type AboutProperty = {
  home: string
  name: string
  country: string | null
  folders: { home: string; name: string; country: string }[]
}
export type WorkspaceExport = {
  id: string
  status: 'queued' | 'building' | 'ready' | 'failed'
  error: string
  file_name: string
  size: number
  created: string
  finished: string | null
  expires: string | null
}
export type WorkspaceExports = { workspace: string; workspace_id: string; exports: WorkspaceExport[]; hours: number }

export type User = { id: string; email: string; name: string }
/** Owner and admin reach every workspace of the organization; the rest only those given to them. */
export type Role = 'owner' | 'admin' | 'member' | 'viewer' | 'guest'
export type Workspace = { id: string; name: string; role: Role }
export type Session = { setup_needed: boolean; user: User | null; workspace: Workspace | null }

export type Person = { id: string; email: string; name: string; role: Role; joined: string }
/** Someone removed, who can be restored with the role they had until `restore_until`. */
export type RemovedPerson = { id: string; email: string; name: string; role: Role; removed: string; restore_until: string }
export type PendingInvite = { id: string; email: string; role: Role; created: string; expires: string }
/** `can_manage` is true for owners and admins; `can_own` for owners alone. `can_email` also needs mail settings. */
export type People = {
  can_manage: boolean
  can_own: boolean
  can_email: boolean
  me: string
  my_role: Role
  members: Person[]
  removed: RemovedPerson[]
  invites: PendingInvite[]
}
/** A guest of the workspace, and whether this brief is given to them. */
export type Guest = { id: string; name: string; email: string; assigned: boolean }
/** A brief given to this login as a guest, in any organization. */
export type MyBrief = { id: string; keyword: string; title: string; status: BriefStatus; workspace_id: string; workspace: string; organisation: string; updated: string }
export type InvitePreview = { email: string; workspace: string; role: Role; has_login: boolean; signed_in: boolean }
/** A new invite or reset link. The token is shown once; the server keeps only its hash. */
export type MadeLink = { token: string; expires: string }
export type MadeInvite = MadeLink & { invite: PendingInvite }

export type Market = { code: string; name: string }
export type Meta = { builder: string; scorer: string; markets: Market[]; search_ready: boolean; fallback_fetch_ready: boolean; language_ready: boolean }

/** A draft marked done: when, by whom, and whether it was edited after. Never part of the score. */
export type DoneInfo = { at: string; by: string; edited_since: boolean }

export type BriefStatus = 'queued' | 'building' | 'choosing' | 'ready' | 'failed'

/** A search result offered for picking. `note` says why a build would skip it by default. `ticked` is
 *  the choice kept with it, once there is one; until then `suggested` is the default. */
export type FoundPage = { keyword: string; rank: number; url: string; domain: string; title: string; note: string | null; suggested: boolean; choosable: boolean; ticked?: boolean; /** Added by address, not found by a search. Its rank is 0. */ added?: boolean }

export type BriefRow = {
  id: string
  keyword: string
  title: string
  country: string
  language: string
  device: string
  status: BriefStatus
  progress: string
  error: string
  target: number
  score: number | null
  weights?: Weights | null
  words: number
  /** The draft has been saved at least once (its revision is past 0). */
  started: boolean
  shared_with: string | null
  /** The folder the brief is in, if any, and the tags it carries. Grouping only. */
  folder: Group | null
  tags: Group[]
  /** The site the brief is written for, if one is chosen. */
  site?: (Group & { host?: string }) | null
  /** Set once the draft is marked done. */
  done?: DoneInfo | null
  created: string
  updated: string
}

/** A folder or a tag. `briefs` is how many briefs are in it, where the list says. */
export type Group = { id: string; name: string; briefs?: number }

export type BriefState = 'building' | 'choosing' | 'ready' | 'failed' | 'done'
export type BriefSort = 'updated' | 'created' | 'keyword' | 'score'

export type BriefPage = {
  items: BriefRow[]
  total: number
  page: number
  page_size: number
  counts: Record<'all' | BriefState, number>
  stats: { briefs: number; at_target: number; with_writer: number; average_score: number | null }
}

/** What a draft's featured image comes to: the first image in the text, the chosen upload or none. Read-only. */
export type ResolvedImage = { id: string | null; url: string; alt: string }
export type FeaturedImage = { mode: 'first' | 'none' | 'chosen'; image: string | null; alt: string; resolved: ResolvedImage | null }
/** How the page looks when it is shared (decision 0120). Blank uses the SEO title and meta description, and `featured` the featured image. */
export type SocialSharing = { title: string; description: string; image: { mode: 'featured' | 'chosen'; image: string | null; resolved: ResolvedImage | null } }
/** The page properties saved with the draft (decision 0054). Never part of the score. */
export type PageProperties = { excerpt: string; featured: FeaturedImage; social: SocialSharing }
export type DraftState = { doc: JSONContent; seo_title: string; description: string; slug?: string; properties?: PageProperties; revision: number; score: number | null; words: number; scorer: string; updated: string; facts_ticked?: string[]; facts_missing?: string[]; facts_ignored?: string[]; ai_check?: AiCheck | null; done?: DoneInfo | null }
/** What a save sends: the draft and the SEO title and meta description written beside it. */
/** The page properties a save sends. `image` goes only with the mode `chosen`. */
export type PropertiesBody = { excerpt: string; featured: { mode: 'first' | 'none' | 'chosen'; image?: string; alt: string }; social: { title: string; description: string; image: { mode: 'featured' } | { mode: 'chosen'; image: string } } }
export type DraftBody = { doc: JSONContent; seo_title: string; description: string; slug?: string; properties?: PropertiesBody; /** The text is a web page just brought in, so History can say so. */ source?: 'import' }
/** Instructions for the writer, kept beside the draft. Never scored, never part of a draft export. */
export type WriterBrief = { doc: JSONContent; revision: number }
export type BriefFull = BriefRow & { data: Brief | null; draft: DraftState; also: string[]; found: FoundPage[]; related?: string[]; pages: string[]; terms_added: string[]; max_upload_bytes: number; writer_brief: WriterBrief; images: Record<string, string>; draft_images: string[]; ai_weights: AiWeights; ai_pages: AiPage[] | null; can_check: boolean; /** The live page this brief is for, until something is in the draft. */ bring_in: string | null }
// `images` comes back from a save through a share link: a writer's copy of each image the draft shows.
export type Saved = Omit<DraftState, 'doc' | 'seo_title' | 'description' | 'facts_ticked' | 'facts_missing' | 'facts_ignored' | 'ai_check' | 'done'> & { weights?: Weights | null; images?: Record<string, string> | null; slug_note?: string | null }

/** An earlier version of a draft (decision 0128). */
export type VersionLabel = { what: 'named' | 'imported' | 'done' | 'before_docs' | 'before_api' | 'before_restore' | 'unsaved' | 'sent'; name?: string; by: string; link: boolean; at: string }
/** Who last saved the text, and how. `by` is blank for a draft from before history was kept. */
export type SavedBy = { at: string; by: string; link: boolean; via: 'app' | 'link' | 'docs' | 'api' | ''; words: number; score: number | null }
export type VersionRow = SavedBy & { id: string; labels: VersionLabel[] }
export type VersionList = { versions: VersionRow[]; more: boolean; now: SavedBy; /** The share link that used most of the room links have, once it is used up. */ filled_by: string | null }
export type VersionFull = VersionRow & { doc: JSONContent; seo_title: string; description: string; slug: string; properties: PageProperties; facts_ticked: string[]; facts_missing: string[]; brief_changed: boolean }
export type RestorePart = 'text' | 'seo_title' | 'description' | 'slug' | 'excerpt' | 'featured' | 'social' | 'facts'
/** What became of a refused save's text: its copy in History, or `saved` when nothing was missing. */
export type UnsavedKept = { id: string | null; saved: boolean }
/** The draft once a version is back in it. `kept` is the version holding what it replaced, for Undo. */
export type Restored = DraftState & { kept: string }

/** What a link to a site's figures shows (decision 0232). */
/** Which of Google's figures a link or a report is about. */
export type About = {
  measures: (keyof Numbers)[]
  type: SearchType
  range: string
  compare: string
  country: string
  device: '' | 'desktop' | 'mobile' | 'tablet'
  only: { on: 'query' | 'page'; operator: 'contains' | 'not_contains'; value: string }[]
  mark: boolean
}
export type LinkShows = About & { screens: string[]; choose_dates: boolean }
export type SiteLink = {
  id: string
  token: string | null
  name: string
  site_id: string
  site: string
  /** Null when another version kept it in a way this one can't read. It opens nothing. */
  shows: LinkShows | null
  /** For a link to a report, which has nothing of its own to show. */
  report_id: string | null
  report: string
  has_password: boolean
  ends: string | null
  made_by: string
  created: string
  revoked: string | null
  last_used: string | null
  /** Who a link to a report is sent to, and when. */
  email: LinkEmail | null
}
export type LinkEmail = { to: string[]; every: 'week' | 'month'; day: number; next_on: string; sent_at: string | null; stopped: number; trouble: string }
export type SiteLinks = {
  links: SiteLink[]
  types: { id: SearchType; screens: { id: string; name: string }[]; position: boolean; devices: boolean }[]
  countries: [string, string][]
}
export type ReportSection = { kind: string; heading: string; rows: number; text: string }
export type ReportSetup = { title: string; about: About; sections: ReportSection[]; fixed: boolean }
/** `about` is null when another version kept it in a way this one can't read. */
export type SiteReport = Omit<ReportSetup, 'about'> & { id: string; site_id: string; about: About | null; kept_at: string | null; made_by: string; updated: string; links: number }
export type SiteReports = {
  reports: SiteReport[]
  /** What a report can be built from. */
  sections: { id: string; name: string; listed: boolean; change: boolean; types: string[] }[]
  types: { id: SearchType; position: boolean; devices: boolean }[]
  countries: [string, string][]
}
/** A part of a report as it is read: `draws` says what shape `answer` has. */
export type ReportPart = { kind: string; draws: string; list: string; heading: string; text: string; answer: unknown }
export type Brand = { name: string; accent: string; logo: string; logo_light: boolean }
export type ReportSeen = Pick<SharedView, 'brand' | 'site' | 'home' | 'measures' | 'type' | 'country' | 'device' | 'only' | 'period' | 'before' | 'mark'> & { title: string; kept: string | null; sections: ReportPart[] }
export type SharedTotals = { now: SomeNumbers | null; before: SomeNumbers | null; absent: boolean; notes: string[] }
export type SharedPublished = { rows: { title: string; address: string; day: string; updated: boolean }[]; total: number; notes: string[] }
/** Only the figures the link shows are there. */
export type SomeNumbers = Partial<Numbers>
export type SharedView = {
  locked: boolean
  /** Whose link it is, as they set it. */
  brand: Brand | null
  /** A link to a report, which is asked for apart. */
  report: boolean
  site: string
  home: string
  screens: { id: string; name: string; kind: string }[]
  measures: (keyof Numbers)[]
  type: SearchType
  country: string
  device: string
  only: LinkShows['only']
  period: DayRange | null
  before: DayRange | null
  dates: { range: string; compare: string; spans: Record<string, DayRange>; first: string; last: string; empty: string[] } | null
  mark: boolean
}
export type SharedChart = {
  now: SomeNumbers | null
  before: SomeNumbers | null
  points: (Omit<ChartPoint, 'now' | 'before'> & { now: SomeNumbers | null; before: SomeNumbers | null })[]
  changing: { day: string; now: SomeNumbers }[]
  absent: boolean
  notes: string[]
}
export type SharedTable = { rows: { name: string; title: string; now: SomeNumbers; before: SomeNumbers | null }[]; total: number; page: number; page_size: number; absent: boolean; notes: string[] }
export type ShareLink = {
  id: string
  /** Null for an ended link, and when the server's link key changed since the link was made: it still opens, but cannot be copied. */
  token: string | null
  label: string
  can_edit: boolean
  /** Can also change the writer's brief. Only ever true with `can_edit`. */
  can_edit_brief: boolean
  created: string
  revoked: string | null
  last_used: string | null
  /** Empty once their account is gone. */
  made_by: string
  brief_id: string
  keyword: string
}

export type SharedBrief = {
  keyword: string
  country: string
  status: BriefStatus
  progress: string
  target: number
  can_edit: boolean
  can_edit_brief: boolean
  label: string
  weights?: Weights | null
  data: Brief | null
  draft: DraftState
  writer_brief: WriterBrief
  max_upload_bytes: number
  ai_weights: AiWeights
  ai_pages: AiPage[] | null
  /** Each upload's address for a copy made through this link. */
  images: Record<string, string>
}

/** API tokens and webhooks, managed by workspace owners. Secrets come back once, when made. */
export type ApiToken = { id: string; name: string; prefix: string; created: string; created_by: string; last_used: string | null; revoked: string | null }
export type WebhookEvent = 'brief.ready' | 'brief.failed' | 'brief.choosing' | 'draft.done' | 'publication.sent' | 'publication.failed'
export type Delivery = {
  id: string
  event: string
  brief_id: string | null
  status: 'pending' | 'delivered' | 'failed'
  attempts: number
  history: { number: number; at: string; response_code: number | null; error: string }[]
  response_code: number | null
  error: string
  created: string
  last_attempt: string | null
  next_attempt: string | null
}
export type Webhook = { id: string; url: string; events: string[]; created: string; revoked: string | null; last_delivery: Delivery | null }
export type Automation = { can_manage: boolean; base_url: string; tokens: ApiToken[]; webhooks: Webhook[] }
export type MadeToken = { token: ApiToken; secret: string }
export type MadeWebhook = { webhook: Webhook; secret: string }

/** The WordPress sites drafts can be sent to (decision 0068). No password is ever sent here. */
export type SeoPlugin = 'none' | 'yoast' | 'rank_math' | 'aioseo' | 'seopress' | 'seo_framework'
export type PublishConnection = {
  id: string
  name: string
  site: { id: string; name: string } | null
  address: string
  site_title: string
  /** The WordPress user it signs in as, and their role there. */
  login: string
  role: string
  is_admin: boolean
  time_zone: string
  who_publishes_live: 'members' | 'admins'
  tokens_publish_live: boolean
  /** The meta description goes in as the excerpt when there is none. */
  description_as_excerpt: boolean
  seo_plugin_found: SeoPlugin
  /** Set by hand. Empty uses the one that was found. */
  seo_plugin_override: SeoPlugin | ''
  connected_by: string
  connected_at: string
  /** Why nothing can be sent until it is reconnected. Empty while it works. */
  stopped: '' | 'access' | 'refused' | 'unreadable'
}
/** A site a draft can be sent to, with what is needed to choose how it is filed there. */
export type SendChoice = Pick<PublishConnection, 'id' | 'name' | 'address' | 'stopped'> & {
  /** `can_publish`: whether the site's own WordPress user may publish one. */
  post_types: { type: string; name: string; singular?: string; taxonomies: string[]; can_publish: boolean }[]
  /** Whether this person may schedule or publish there, or change what is live. */
  can_go_live: boolean
  /** The site's own, which every time here is by. */
  time_zone: string
  can_add_categories: boolean
  /** Whether the site takes the SEO and social sharing fields, takes them without confirming it, or doesn't. */
  seo: 'yes' | 'unconfirmed' | 'no'
  description_as_excerpt: boolean
}
export type SiteTerm = { id: number; name: string }
/** `date` is when to publish it if it is scheduled, by the site's clock: "2027-01-05T09:00". */
export type Filing = { post_type: string; status: string; date: string | null; categories: SiteTerm[]; tags: SiteTerm[] }
export type SeoField = 'title' | 'description' | 'social_title' | 'social_description' | 'social_image'
export type LeftOut = { seo?: SeoField[]; seo_still?: SeoField[]; seo_unconfirmed?: boolean; seo_nowhere?: boolean; featured?: boolean; unchecked?: boolean; older?: boolean; adopted?: boolean; recovered?: boolean; raced?: boolean }
/** Why the last send stopped to ask, having written nothing. `version` goes back as `overwrite`. */
export type Asks = { why: 'changed' | 'unsure' | 'trashed' | 'deleted' | 'live' | 'exists' | 'unchecked'; version: string; link: string; keeps_versions: boolean; found?: FoundPost | null; seen?: SeenPost | null }
/** One that was found on the site and couldn't then be read. */
export type SeenPost = { title: string; link: string }
/** A post on the site already. `by` is what found it: the page the draft came from, one `near` that
 *  address (only its query differs), or its slug.
 *  `nested` is whether it is under another page. `other` is the keyword of another brief here that last sent to it. */
export type FoundPost = { id: number; type: string; title: string; link: string; status: string; slug: string; nested: boolean; by: 'source' | 'near' | 'slug'; can_update: boolean; version: string; keeps_versions: boolean; other: string }
/** What the site says before anything is sent. `missing` is the page the draft came from, if it isn't there.
 *  `unchecked` is that the site couldn't be looked through, or `seen` found and not read. */
export type SendAhead = { address: string; found: FoundPost | null; missing: string; unchecked: boolean; seen?: SeenPost | null }
export type ListedPost = { id: number; type: string; title: string; link: string; status: string }
/** The person's answers to that. */
export type SendAnswers = { overwrite?: string; live?: boolean; as_new?: boolean }
export type Publication = {
  connection: string
  settings: Filing
  /** Whether someone picked the status. If not, a post there already keeps its own. */
  status_chosen: boolean
  sending: boolean
  progress: string
  error: string
  left_out: LeftOut
  asks: Asks | null
  /** `asked_slug` is the one sent; WordPress may have given it another. `linked` is a post that was
   *  there before the draft, which can be unlinked until something is sent to it. */
  post: { link: string; edit_link: string; status: string; date: string | null; slug: string; asked_slug: string; linked?: boolean; can_unlink?: boolean } | null
  sent_at: string | null
}
/** A brief's WordPress section. People who only read get `seen` and nothing else. */
export type SendingInfo = {
  can_send: boolean
  chosen: string | null
  connections: SendChoice[]
  publications: Publication[]
  seen: { site: string; status: string; link: string }[]
}
export type SendAttempt = {
  status: string
  link: string
  id: string | null
  at: string | null
  by: string | null
  site: string | null
  action: 'create' | 'update' | null
  sending: boolean
  error: string
  left_out: LeftOut
  asked: '' | Asks['why']
}
export type SentPost = { title: string; slug: string; status: string; excerpt: string; seo_title: string; description: string; social_title: string; social_description: string; social_image: boolean; categories: string[]; tags: string[]; featured: boolean; images: number; content: string }

export type PublishConnections = { connections: PublishConnection[]; problem: string | null }
/** WordPress found at an address. Without `authorise_url`, a password is pasted instead. */
export type FoundWordPress = { state: string; address: string; site_title: string; authorise_url: string | null; approval_needs_https: boolean; profile_url: string }

/** What paid calls cost, in US dollars, split by kind (decision 0050). */
export type Cost = {
  total: number
  kinds: { search: number; answers: number; pages: number }
  calls: number
  cached: number
}
export type BriefCost = Cost & { brief_id: string | null; label: string; exists: boolean }
export type PersonCost = Cost & { user_id: string | null; token_id: string | null; label: string }
export type Usage = {
  workspace_id: string
  month: string
  current_month: string
  total: Cost
  briefs: BriefCost[]
  people: PersonCost[]
  /** Units of 1,000 characters sent to Google, which does not report what they cost. */
  google_units: number
  months: { month: string; total: number }[]
  budget: { usd: number | null; spent: number; left: number | null }
  can_manage_budget: boolean
}
/** Search Console figures. Null where there is nothing to work one out from. */
export type Numbers = { clicks: number; impressions: number; ctr: number | null; position: number | null }
export type DayRange = { start: string; end: string }
/** How a site stands with Search Console, and the dates its figures can be shown for (decision 0110). */
export type SiteSearch = {
  state: 'connect' | 'importing' | 'waiting' | 'ready'
  importing: boolean
  /** An import is under way that nothing on the screen has to wait for. */
  updating?: boolean
  days_done: number
  days_total: number
  problem: string
  range: string
  compare: string
  /** The dates with a name that can be chosen, by it. */
  spans: Record<string, DayRange>
  /** The first and last day with figures, and the days between without any. */
  first: string | null
  last: string | null
  empty: string[]
  period: DayRange | null
  before: DayRange | null
  missing: { days: number; first: string; last: string } | null
  partial: boolean
}
export type SitePageRow = {
  id: string
  address: string
  /** Empty until the page is read. */
  title: string
  brief: string | null
  /** Empty with none chosen and nothing to suggest one from. */
  keyword: string
  keyword_source: 'chosen' | 'brief' | 'suggested' | ''
  /** A query that does clearly better than the one a person chose. */
  keyword_better: string
  keyword_position: number | null
  keyword_shared: boolean
  /** The live page's content score, or null until it is scored. */
  score: number | null
  score_at: string | null
  /** Its target keyword has changed since it was scored. */
  score_old: boolean
  /** Why the last try to score it failed. */
  score_error: string
  /** That was the site turning the read away. */
  score_refused: boolean
  /** The brief for its keyword was built to score it, so building one costs nothing more. */
  paid: boolean
  now: Numbers | null
  before: Numbers | null
  queries: number | null
  /** Google Analytics' figures, when they are asked for. Null when it has none for these dates. */
  visits?: Visits | null
  visits_before?: Visits | null
}
export type ScoringRun = { state: 'queued' | 'running' | 'done' | 'stopped' | 'failed'; total: number; done: number; failed: number; error: string }
/** What scoring pages could cost at most, before anything is spent. */
export type ScoringCost = { pages: number; without_keyword: number; cost: number }
export type SitePageList = {
  rows: SitePageRow[]
  total: number
  all: number
  unread: number
  page: number
  page_size: number
  cost: number
  cost_paid: number
  /** The last time pages were scored, until it is cleared away. */
  scoring: ScoringRun | null
  /** Null for someone who may not see the figures. */
  search: SiteSearch | null
  /** Whether the site has a Google Analytics property. */
  analytics?: boolean
  visits?: VisitsAbout | null
}
/** What Google Analytics' figures beside search are, and lack (decision 0144). `missing` is the days with none, and `short` those with only some of the site's properties. */
export type VisitsAbout = { measures: VisitMeasure[]; currency: string; revenue_unknown: '' | 'hidden' | 'currencies'; missing: number; short: number; compared: boolean }
export type Reason = 'losing' | 'close'
/** How a page's potential clicks were worked out: the larger of what it lost, and what its keyword would bring at position 3. */
export type ClickEstimate = { clicks: number; lost: number; impressions: number | null; now: number | null; position: number | null; then: number | null }
/** A page worth working on. No estimate until the site has enough figures for one. */
export type Opportunity = SitePageRow & { why: Reason[]; estimate: ClickEstimate | null }
export type OpportunityList = {
  rows: Opportunity[]
  total: number
  all: number
  dismissed: number
  /** How many pages the site has at all, and how many of those have no title yet. */
  pages: number
  unread: number
  page: number
  page_size: number
  /** The share of people who click on this site at position 3. */
  rate: number | null
  cost: number
  cost_paid: number
  scoring: ScoringRun | null
  search: SiteSearch
}
/** A site in one line. Null for someone who may not see figures, and without any. */
export type SiteSummary = { pages: number; scored: number; search: SiteSearch | null; now: Numbers | null; before: Numbers | null; opportunities: number | null }
/** What choosing dates needs to know. */
export type DateSearch = Pick<SiteSearch, 'range' | 'compare' | 'spans' | 'first' | 'last' | 'empty' | 'period' | 'before'>
/** How one site did beside the others, over the dates they share (decision 0220). */
export type SiteFigures = {
  id: string
  state: 'importing' | 'waiting' | 'counting' | 'ready'
  importing: boolean
  days_done: number
  days_total: number
  problem: string
  first: string | null
  last: string | null
  now: Numbers | null
  /** Null too when the two can't be compared fairly, and `unfair` says why. */
  before: Numbers | null
  unfair: '' | 'stopped' | 'started' | 'gaps' | 'none'
  partial: boolean
  /** At each point, oldest first. Null is unknown. */
  clicks: (number | null)[]
  clicks_before: (number | null)[]
}
/** How one person wants a site on their own screen. */
export type SiteChoice = { site_id: string; pinned: boolean; hidden: boolean }
/** Some of the workspace's sites. One not shared is seen only by its owner. */
export type GroupOfSites = { id: string; name: string; shared: boolean; can_change: boolean; mine: boolean; sites: string[] }
/** A site not in a group's total: part of others (`by`), or without the figures for it. */
export type LeftSite = { site_id: string; why: 'inside' | 'overlaps' | 'waiting' | 'stopped' | 'started' | 'gaps' | 'none'; by: string[] }
/** One site that took over from another (decision 0224). */
export type SiteMove = { id: string; old: string; new: string; moved_on: string }
export type MovedState = 'elsewhere' | 'broken' | 'missing' | 'home' | 'unseen' | 'across' | 'waiting'
export type MovedPage = {
  /** Its old addresses, most clicks first, and how many more there are. */
  old: string[]
  more: number
  to: string | null
  by: 'redirect' | 'person' | 'address' | ''
  state: MovedState
  before: number
  now_old: number | null
  now_new: number | null
}
export type MovePoint = DayRange & { old: number | null; new: number | null; total: number | null; part: boolean }
export type MoveReport = {
  move: SiteMove
  /** The newest days since the move, and the same weekdays just before it. */
  now: DayRange | null
  before: DayRange | null
  clicks_before: number | null
  clicks_old: number | null
  clicks_new: number | null
  partial: boolean
  last_year: number | null
  points: MovePoint[]
  counts: Partial<Record<MovedState, number>>
  clicks: Partial<Record<MovedState, number>>
  pages: MovedPage[]
  page: number
  size: number
  total: number
  unread: number
  waiting: string[]
  shared: boolean
  /** Whether figures of those waiting are only being added up. */
  counting: boolean
  /** Other sites that moved to the same new one, so its clicks include theirs. */
  also: string[]
  split: string[]
}
export type AllSites = {
  dates: (Omit<DateSearch, 'empty'> & { step: number }) | null
  sites: SiteFigures[]
  choices: SiteChoice[]
  groups: GroupOfSites[]
  /** Of the group asked for. */
  total: { now: Numbers | null; before: Numbers | null; points: ChartPoint[]; partial: boolean; counted: string[]; left: LeftSite[] } | null
  moves: SiteMove[]
  counting: boolean
}
/** What one site has of a search or page seen across several. */
export type OfSite = { site_id: string; now: Numbers; before: Numbers | null }
/** Searches or pages of several sites together (decision 0225). */
export type AcrossSites = {
  dates: AllSites['dates']
  groups: GroupOfSites[]
  /** Those whose clicks changed, the most first, each with its sites. */
  moved: { name: string; now: number; before: number; sites: OfSite[] }[]
  /** Searches two or more of the sites compete for in a country. */
  shared: { name: string; country: string; short: string; clicks: number; impressions: number; sites: OfSite[] }[]
  page: number
  size: number
  total: number
  counted: string[]
  left: LeftSite[]
  even: boolean
  top: number
  partial: boolean
  counting: boolean
}
/** A site that lost clicks over its own last 28 days (decision 0222). */
export type SiteFall = {
  site_id: string
  period: DayRange
  against: DayRange
  now: Numbers
  before: Numbers
  lost: number
  /** Those beyond what it lost at this time last year, which is a share in percent. */
  beyond: number
  last_year: number | null
  cause: 'shown' | 'clicked' | 'both'
  /** Its last day with figures. After it, it wasn't shown at all. */
  last: string
  page: { address: string; clicks: number } | null
}
export type Attention = { problems: { said: string; sites: string[] }[]; falls: SiteFall[]; seasonal: string[] }
/** A search the site is shown for that none of its pages is about (decision 0115). */
export type Idea = {
  keyword: string
  impressions: number
  position: number
  /** What Google shows for it now, and which of the site's pages that is, if it is one. */
  address: string
  page: string | null
  title: string
  brief: string | null
  /** A brief for it costs nothing more. */
  paid: boolean
}
export type IdeaList = { rows: Idea[]; total: number; all: number; dismissed: number; pages: number; page: number; page_size: number; cost: number; search: SiteSearch }
/** What a brief for each of some pages or ideas could cost at most. */
export type OptimizeCost = { to_build: number; have_brief: number; without_keyword?: number; cost: number }
/** A day or a week of figures, beside the one it is compared with. */
export type ChartPoint = DayRange & {
  now: Numbers | null
  before: Numbers | null
  before_start: string | null
  before_end: string | null
  /** Some of its days are missing, and of the one it is beside. */
  part: boolean
  part_before?: boolean
}
/** A kind of Google search, as Google keeps them apart (decision 0113). `-ai` is a part of the one it is named for. */
export type SearchType = 'web' | 'web-ai' | 'multimodal' | 'multimodal-ai' | 'image' | 'video' | 'news' | 'discover' | 'discover-ai' | 'google-news'
export type PerformanceList = 'queries' | 'pages' | 'countries' | 'devices' | 'dates'
export type Performance = {
  search: SiteSearch
  type: SearchType
  types: { id: SearchType; part_of: SearchType | null }[]
  lists: PerformanceList[]
  /** Whether Google gives a position for it. */
  position: boolean
  /** Most shown first: as Google writes it, and in two letters, which is empty for one it couldn't place. */
  countries: [string, string][]
  chart: {
    now: Numbers
    before: Numbers | null
    points: ChartPoint[]
    /** Days Google may still change, which are in none of the figures. */
    changing: (Numbers & { day: string })[]
    counted: string
    /** Nothing is known for these dates, or for this split, so `now` is not a real 0. */
    absent: boolean
    /** A filter needs queries by name, and Google names only some. */
    rare_left_out: boolean
  } | null
}
/** What people call a site. `suggested` is from its name and address, and used only once added. */
export type BrandWords = { words: string[]; never: string[]; suggested: string[] }
export type BrandPreview = { first: string | null; last: string | null; total: number; clicks: number | null; rows: { query: string; clicks: number; impressions: number; misspelled: boolean }[] }
type PerformanceTotals = NonNullable<Performance['chart']>
/** One way of telling branded searches apart (decision 0162). Without `branded`, `why` says why. */
export type BrandSplit = {
  by: 'words' | 'google'
  branded: PerformanceTotals | null
  other: PerformanceTotals | null
  /** What is on neither side, or null when nobody can say. */
  neither: { clicks: number; impressions: number } | null
  since: string | null
  missing: number
  why: string
}
export type AnonymizedAmount = { clicks: number; impressions: number; anonymized_clicks: number; anonymized_impressions: number }
/** Searches Google counts and doesn't name (decision 0163). Without `now`, `why` says why. */
export type AnonymizedQueries = {
  now: AnonymizedAmount | null
  /** Only when every day of both periods is measured. */
  before: AnonymizedAmount | null
  points: { start: string; end: string; now: AnonymizedAmount | null }[]
  pages: (AnonymizedAmount & { address: string })[]
  pages_total: number
  days: number
  days_asked: number
  days_missing: number
  days_cut: number
  pages_days: number
  counted: 'property' | 'page'
  pages_why: string
  why: string
}
/** `filters` is as the address writes them. */
export type GroupKind = 'page' | 'query'
export type SiteGroup = { id: string; kind: GroupKind; name: string; priority: boolean; can_change: boolean }
export type SiteGroupDetail = SiteGroup & { /** As `filters` writes them. */ rules: string; added: string[]; removed: string[] }
export type SiteGroups = { groups: SiteGroup[]; tags: { id: string; name: string }[] }
/** Without figures for who may not see them. `clicks` is over the newest 28 days. */
export type GroupPreview = { total: number; rows: { name: string; title: string; clicks: number | null }[] }
export type GroupSuggestion = { name: string; rules: string; count: number; examples: string[] }
export type GroupFigures = {
  /** `problem` says why nothing can be said of one, and the others still show. */
  rows: { id: string; count: number | null; now: Numbers | null; before: Numbers | null; problem: string }[]
  search: SiteSearch | null
  missing: number
  missing_before: number
}
export type SavedFilter = { id: string; name: string; filters: string; shared: boolean; mine: boolean; can_change: boolean }
export type PerformanceRow = {
  name: string
  /** A country in two letters. */
  short: string
  now: Numbers
  before: Numbers | null
  /** Of the page, or of the page that got the most from the query. */
  address: string
  /** Null when that isn't one of the site's own pages. */
  page: SitePageRow | null
}
export type PerformanceTable = {
  by: PerformanceList
  rows: PerformanceRow[]
  total: number
  page: number
  page_size: number
  /** Of every row, not only those on this page. */
  clicks: number
  counted: string
  absent: boolean
  partial: boolean
  bands: Record<'3' | '10' | '20' | 'more', number> | null
  cost: number
  cost_paid: number
}
export type QueryDetail = { now: Numbers; before: Numbers | null; points: ChartPoint[]; pages: PerformanceRow[] }
export type PageLinkIn = { page: string; address: string; title: string; words: string[]; in_text: boolean }
export type PageLinkOut = { page: string | null; address: string; title: string; words: string[]; in_text: boolean; status: number | null; broken: boolean; redirected: boolean; final: string }
export type PageLinks = { into: PageLinkIn[]; out: PageLinkOut[] | null; read: number; listed: number }
export type SitePageDetail = { points: ChartPoint[]; searches: (Numbers & { query: string })[] }

// --- crawlers (decisions 0185 to 0187) --------------------------------------------------------

export type CrawlerKind = 'search' | 'ai-answers' | 'ai-training' | 'seo' | 'preview' | 'other'
export type CrawlerCheck = 'verified' | 'failed' | 'none'
export type ByKind = Record<CrawlerKind, number>
/** `now` is null when nothing came in on any of its days, which is not the same as no requests. */
export type CrawlerPoint = DayRange & { now: ByKind | null; part: boolean }
/** As a SiteSearch has them, so one date picker serves both. */
export type CrawlerDates = { range: string; compare: string; spans: Record<string, DayRange>; first: string; last: string; newest: string; empty: string[]; period: DayRange; before: DayRange | null }
export type CrawlerNamed = { id: string; name: string; kind: CrawlerKind }
export type CrawlerRow = CrawlerNamed & { maker: string; about: string; now: number; before: number | null; errors: number; pages: number; last: string | null; checks: Record<CrawlerCheck, number> }
export type CrawlerStatus = { status: number; now: number; before: number | null; pages: number }
export type Crawled = {
  /** `none` before anything is set up, and `waiting` until something from a crawler comes. */
  state: 'none' | 'waiting' | 'ready'
  dates: CrawlerDates | null
  /** `now` is null when nothing came in on any of the days, which is not the same as no requests. */
  chart: { now: ByKind | null; before: ByKind | null; points: CrawlerPoint[] } | null
  crawlers: CrawlerRow[]
  statuses: CrawlerStatus[]
  known: CrawlerNamed[]
  /** Nearly every check fails, so the log probably has the address of something in front of the site. */
  suspect: boolean
  elsewhere: number
  lost: number
  /** A log file is still being read or counted. */
  counting: boolean
  kept_at: string | null
}
export type CrawledAddress = { at: string; address: string; page: string | null; title: string; now: number; before: number | null; crawlers: CrawlerNamed[]; of: number; last: string; status: number }
export type CrawledAddresses = { rows: CrawledAddress[]; total: number; page: number; page_size: number }
export type MissedPage = { page: string; at: string; address: string; title: string; last: string | null }
export type MissedPages = { rows: MissedPage[]; total: number; all: number; page: number; page_size: number }
export type AiStep = 'read' | 'asked' | 'never'
/** A page of the site, and whether an AI crawler was given it. `last` and `status` are of its last request. */
export type AiRead = { page: string; address: string; title: string; step: AiStep | 'unknown'; reads: number | null; asks: number | null; crawlers: CrawlerNamed[]; of: number; last: string | null; status: number | null; visits: number | null }
/** `steps` and `visits` are of every page of the site, whatever is searched for. A state of `none` is a site without Google Analytics, and `complete` means a page with none found had none. */
export type AiReads = { rows: AiRead[]; total: number; steps: Record<AiStep, number> | null; visits: { state: 'none' | 'absent' | 'held'; complete: boolean; missing: number; unfinished: number; sampled: number; held_back: number; rolled_up: number; sessions: number; pages: number }; page: number; page_size: number }
/** An address the site never had, with the page whose address is nearest. */
export type UnknownAddress = Omit<CrawledAddress, 'page' | 'title'> & { closest: { page: string; address: string; title: string } | null }
export type UnknownAddresses = { rows: UnknownAddress[]; total: number; page: number; page_size: number }
export type CrawlerHistory = {
  dates: CrawlerDates
  points: CrawlerPoint[]
  crawlers: (CrawlerNamed & { requests: number; last: string; status: number })[]
  requests: number
  last: string | null
  failed: number
  latest: { at: string; crawler: string; check: CrawlerCheck; status: number }[]
}
export type OneCrawled = { address: string; row: SitePageRow | null; search: SiteSearch | null; cost: number; cost_paid: number; history: CrawlerHistory | null }
export type LogCounts = { lines: number; kept: number; people: number; inner: number; outside: number; dates: number; unreadable: number }
export type LogFile = { id: string; name: string; status: 'reading' | 'counting' | 'done' | 'failed'; error: string; counts: LogCounts; found: { new: number; repeats: number; late: number; lost: number }; started: string }
/** `address` is the whole of it, and `public` whether something outside this network could get there. */
/** Our Worker in the site's Cloudflare account (decision 0240). `fail_open` is false when Cloudflare didn't say it is. */
export type AtCloudflare = { zone: string; worker: string; routes: string[]; fail_open: boolean; connected_at: string }
export type CrawlersConnected = { log: CrawlerLog; note: string }
export type CrawlerLog = { on: boolean; path: string; address: string; public: boolean; install: string; install_public: boolean; cloudflare: AtCloudflare | null; secret: string; received_at: string | null; received: LogCounts | null; first_kept_at: string | null; kept_at: string | null; lost: number; uploads: LogFile[] }
// --- the Analytics screen (decision 0143) ---
export type VisitMeasure = 'sessions' | 'new_people' | 'engagement' | 'key_events' | 'revenue'
/** Null for what Google can't say, which is never 0. `engagement` is from 0 to 1, `time` in seconds for each visit. */
export type Visits = Record<VisitMeasure | 'time', number | null>
export type VisitPoint = DayRange & { now: Visits | null; before: Visits | null; before_start: string | null; before_end: string | null; part: boolean }
/** One Google may still change. Missing when it isn't in, though a later one is. */
export type VisitDay = Visits & { day: string; missing: boolean }
export type VisitList = 'channels' | 'sources' | 'ai' | 'pages' | 'countries' | 'devices' | 'events' | 'dates'
/** `ai` with no value is every AI tool at once. */
export type VisitCut = 'channel' | 'source' | 'ai' | 'country' | 'device' | 'event'
export type VisitScreen = {
  search: SiteSearch
  lists: VisitList[]
  measures: VisitMeasure[]
  /** What revenue is in, in three letters. */
  currency: string
  /** Why some of it is unknown. */
  revenue_unknown: '' | 'hidden' | 'currencies'
  /** What the totals leave out: in days, and in visits for `nowhere`. */
  left_out: { short: number; sampled: number; held_back: number; rolled_up: number; nowhere: number } | null
  chart: { now: Visits; before: Visits | null; points: VisitPoint[]; changing: VisitDay[]; absent: boolean } | null
}
export type VisitRow = {
  /** As Google writes it, and in two letters for a country. */
  name: string
  now: Visits
  before: Visits | null
  address: string
  /** Null when it isn't one of the site's own pages. */
  page: SitePageRow | null
}
export type VisitTable = {
  by: VisitList
  rows: VisitRow[]
  total: number
  page: number
  page_size: number
  /** Sessions, or key events for a list of those, over every row. */
  whole: number
  absent: boolean
  /** Google won't split these figures that way. */
  refused: boolean
  /** Days the totals have and this list doesn't. */
  missing: number
  held_back: number
  rolled_up: number
  cost: number
  cost_paid: number
}
export type PageVisits = {
  period: DayRange
  before_period: DayRange | null
  now: Visits
  before: Visits | null
  points: VisitPoint[]
  measures: VisitMeasure[]
  currency: string
  absent: boolean
  channels: VisitRow[]
  sources: VisitRow[]
  events: VisitRow[]
  /** The lists that are short of some days of these dates, or have none of them. */
  lacks: { by: VisitList; absent: boolean; missing: number }[]
}
/** An address people landed on that the site has no page at (decision 0146). */
export type NotFoundRow = {
  name: string
  address: string
  title: string
  views: number
  before: number | null
  /** A host and a path. Empty when Google doesn't know. */
  came: { source: string; views: number }[]
  more: number
  /** The AI tools that led people there. */
  ai: { source: string; views: number }[]
  made_up: boolean
  was_page: boolean
  nearest: { id: string; address: string; title: string } | null
}
export type NotFoundTitles = { titles: string[]; usual: boolean }
export type NotFoundList = NotFoundTitles & {
  search: SiteSearch
  rows: NotFoundRow[]
  total: number
  views: number
  page: number
  page_size: number
  absent: boolean
  refused: boolean
  /** An import is under way that could bring what is absent. */
  coming: boolean
  missing: number
  compared: boolean
  /** Google estimated some of it, or left small numbers out. */
  partial: boolean
}
/** The same on the very dates of a Search Console chart, for the site or one page (decision 0144). */
export type VisitsBeside = Omit<PageVisits, 'period' | 'before_period' | 'now'> & {
  connected: boolean
  /** The page's address is told from another only by what follows its "?". */
  queried?: boolean
  now: Visits | null
  changing: VisitDay[]
  revenue_unknown: '' | 'hidden' | 'currencies'
  /** Days of the period with no figures, and with only some of the site's properties. */
  missing: number
  short: number
}
export type Linker = { page: string; address: string; title: string; phrase: string; source: LinkSource; words: string; sentence: string; impressions: number | null }
export type Linkers = { state: 'no_site' | 'no_words' | 'not_listed' | 'ready'; matches: Linker[]; read: number; listed: number }

// --- reports (decision 0150) -------------------------------------------------------------------

/** Every value a report's setting can have. */
export type SettingValue = number | string
export type ReportSetting = {
  kind: 'number' | 'choice'
  name: string
  label: string
  help: string
  default: SettingValue
  least: number | null
  most: number | null
  whole: boolean | null
  options: [string, string][]
}
export type ReportKind = 'count' | 'average' | 'change' | 'position' | 'percent' | 'text' | 'date'
export type ReportInfo = { key: string; title: string; about: string; needs_search: boolean; /** Whether its dates are chosen. */ dates: boolean; /** Whether there is something to draw above its table, asked for by itself. */ chart?: boolean; /** What its rows can be filtered by. */ filters?: Field[]; settings: ReportSetting[] }
export type SavedReport = { id: string; report: string; name: string; settings: Record<string, SettingValue>; range: string }
export type ReportList = { reports: ReportInfo[]; saved: SavedReport[]; search: SiteSearch | null }
/** Its headline figure and one sentence. No value is unknown, which is never 0. */
export type ReportCard = { value: number | null; kind: ReportKind; label: string; sentence: string }
export type ReportColumn = { key: string; label: string; kind: ReportKind; help: string; shaded?: boolean }
/** Which of a few pages was first on each day. `led` is by day from `start`, a number into `addresses`. */
/** Columns over time, each made of the same few parts. `values` is null when too much of one is missing. */
export type ReportStack = { kind: 'stack'; title: string; parts: string[]; steps: { start: string; end: string; values: number[] | null; part: boolean }[] }
/** A figure for every day from `start`, drawn as a calendar. Null is a day that hasn't come in. */
export type ReportDays = { kind: 'days'; title: string; start: string; values: (number | null)[] }
export type ReportTurns = { start: string; addresses: string[]; led: (number | null)[] }
export type ReportRow = {
  /** Tells it from another with the same name. */
  id: string
  name: string
  on: 'query' | 'page'
  values: Record<string, number | string | null>
  /** Of the page, or of the page that got the most from the search. */
  address: string
  why: string
  turns?: ReportTurns | null
  /** For a search that is followed: for this page, or for the whole site when null. */
  follows?: { page: string | null } | null
  /** By column, how dark to draw it, from 0 to 1. Nothing for a column that isn't shaded. */
  shades?: Record<string, number>
  /** Null when that isn't one of the site's own pages. */
  page: SitePageRow | null
}
export type ReportAnswer = {
  report: ReportInfo
  settings: Record<string, SettingValue>
  search: SiteSearch | null
  /** The dates it is about, for a report whose dates aren't chosen. */
  over?: string
  /** Null until there are figures to make it from. */
  card: ReportCard | null
  columns: ReportColumn[]
  rows: ReportRow[]
  total: number
  page: number
  page_size: number
  sort: string
  direction: 'asc' | 'desc'
  /** What its rows are. */
  on: 'query' | 'page'
  how: string[]
  left_out: string[]
  empty: string
  offer: { label: string; settings: Record<string, SettingValue> } | null
  cost: number
  cost_paid: number
}

/** Whether Google has a site's pages in its index (decisions 0195 and 0196). */
export type IndexStatus = 'indexed' | 'not-indexed' | 'unknown'
export type IndexProblem = '' | 'connect' | 'reconnect' | 'keys' | 'api-off' | 'no-access' | 'quota' | 'unreachable'
export type IndexThrough = {
  site_url: string
  pages: number
  /** How many of the site's pages can be checked by themselves in a day. */
  share: number
  checked_today: number
  /** What Google allows the property in a day, and what this install has used of it. */
  limit: number
  used: number
  problem: IndexProblem
  paused_until: string | null
}
export type IndexNow = { state: 'queued' | 'running' | 'done' | 'failed'; total: number; done: number; error: string }
export type IndexChecking = {
  state: 'connect' | 'off' | 'on'
  checking: boolean
  next_due: string | null
  pages: number
  checked: number
  indexed: number
  /** Pages in none of the site's properties. */
  outside: number
  /** Pages in a property that Google hasn’t answered for yet. */
  waiting: number
  round_days: number | null
  has_figures: boolean
  properties: IndexThrough[]
  /** The last check someone asked for, while there is something to say of it. */
  now: IndexNow | null
}
export type IndexReason = { reason: string; indexed: boolean; pages: number; meaning: string }
export type IndexNeed = 'dropped' | 'new-out' | 'sitemap-out' | 'other-address' | 'clicks-no-sitemap' | 'stale'
export type IndexRow = {
  id: string
  address: string
  title: string
  status: IndexStatus
  reason: string
  clicks: number | null
  crawled: string | null
  checked: string | null
  changed: string | null
  google_address: string
  own_address: string
  rich: '' | 'PASS' | 'PARTIAL' | 'FAIL' | 'NEUTRAL'
  rich_types: string[]
  dropped: string | null
  needs: IndexNeed[]
  /** The property whose allowance it uses. Empty when it can't be checked. */
  site_url: string
}
export type IndexList = {
  rows: IndexRow[]
  total: number
  page: number
  page_size: number
  counts: { indexed: number; not_indexed: number; unknown: number }
  reasons: IndexReason[]
  /** No number where it can't be said. */
  /** `pages` is null when it can't be said, and `least` when there may be more. `figures`: what is missing is Search Console's figures. */
  needs: { need: IndexNeed; pages: number | null; least: boolean; figures: boolean }[]
  /** The address of the sitemap the list is narrowed to. */
  sitemap: string
  days: { day: string; pages: number; checked: number; indexed: number }[]
}
export type IndexSitemap = {
  id: string
  address: string
  /** The index it is in. */
  within: string | null
  index: boolean
  kind: string
  pending: boolean
  submitted: string | null
  downloaded: string | null
  warnings: number
  errors: number
  google_pages: number | null
  /** When its file was last read here, why it couldn't be the last time, and what it held. */
  read: string | null
  error: string
  holds: number | null
  away: number | null
  indexed: number | null
  not_indexed: number | null
  unknown: number | null
  link: string
}
export type IndexSitemaps = { connected: boolean; reading: boolean; checked: string | null; problem: IndexProblem; sitemaps: IndexSitemap[] }
export type IndexChange = { seen: string; address: string; status: IndexStatus; reason: string; google_address: string; own_address: string; robots: string; indexing: string; fetch: string; rich: string }
export type IndexDetail = {
  row: IndexRow
  meaning: string
  robots: string
  indexing: string
  fetch: string
  crawled_as: string
  google_canonical: string
  user_canonical: string
  first_checked: string | null
  error: string
  sitemaps: string[]
  linked_from: string[]
  link: string
  rich: { type: string; items: number; issues: { message: string; error: boolean }[] }[]
  history: IndexChange[]
}

export type VitalsMetric = 'lcp' | 'inp' | 'cls'
export type VitalsForm = 'phone' | 'desktop'
export type VitalsState = 'passes' | 'fails' | 'unsure' | 'none' | 'unknown'
export type VitalsRating = '' | 'good' | 'improve' | 'poor'
export type VitalsProblem = '' | 'key' | 'api-off' | 'quota' | 'unreachable'
export type VitalsWeek = { day: string } & Record<VitalsMetric, number | null>
type VitalsFigures = { state: VitalsState; ratings: Record<VitalsMetric, VitalsRating> } & Record<VitalsMetric, number | null>
export type Vitals = VitalsFigures & {
  /** The parts of visits that were good, needed improving and were poor. */
  spread: Partial<Record<VitalsMetric, number[]>>
  first_day: string | null
  last_day: string | null
  /** The address the figures are for, when it isn't the one asked about. */
  measured: string
  checked: string | null
  error: '' | 'no-answer' | 'bad-address'
  /** The figures for the 28 days up to each day. */
  history: VitalsWeek[]
}
export type VitalsStanding = {
  /** Whether the install has a key to ask Google with. */
  ready: boolean
  on: boolean
  reading: boolean
  problem: VitalsProblem
  pages: number
  origin: string
  site: Record<VitalsForm, Vitals>
  shares: Record<VitalsForm, { pages: Record<VitalsState, number>; clicks: Record<VitalsState, number> | null }>
}
export type VitalsRow = VitalsFigures & { id: string; address: string; title: string; clicks: number | null }
export type VitalsList = { rows: VitalsRow[]; total: number; page: number; page_size: number }
export type VitalsPage = { id: string; address: string; title: string; clicks: number | null } & Record<VitalsForm, Vitals>

/** A Bing Webmaster Tools API key (decision 0180). The key itself is never sent back. */
export interface BingKey {
  id: string
  name: string
  added: string
  added_by: string
  problem: '' | 'refused'
}
export interface BingFound {
  url: string
  key_id: string | null
  verified: boolean
  sites: { id: string; name: string }[]
  matches: boolean
  kept: boolean
}
export interface BingFoundList {
  sites: BingFound[]
  problems: Record<string, 'refused' | 'unreachable'>
}
export interface BingDays {
  days: number
  first: string
  last: string
  missing: number
}
export interface BingSite {
  id: string
  url: string
  status: 'idle' | 'queued' | 'importing' | 'waiting' | 'done' | 'stopped' | 'failed'
  error: string
  total: number
  done: number
  waiting_until: string | null
  imported_at: string | null
  asked: boolean
  automatic: boolean
  next_due: string | null
  shared: number
  covers_more: boolean
  totals: BingDays | null
  searches: { dates: number; first: string; last: string; grain: '' | 'day' | 'week' } | null
  crawl_days: number
  linked_pages: number
  lists: { method: string; rows: number; error: string; asked: string }[]
  skipped: number
}
export interface SiteBing {
  keys: boolean
  kept: boolean
  bing: BingSite | null
}
export interface BingKept {
  id: string
  url: string
  totals: BingDays | null
  imported_at: string | null
}
export interface BingWarning {
  site_id: string
  url: string
  message: string
  imported_at: string | null
}

/** The Bing screen (decision 0181). */
export type BingPerformance = {
  search: SiteSearch
  url: string
  covers_more: boolean
  lists_grain: string
  chart: { now: Numbers | null; before: Numbers | null; points: ChartPoint[]; uneven: boolean; grain: string } | null
}
export type BingListed = { name: string; now: Numbers; before: Numbers | null; page_id: string | null; page_address?: string | null }
export type BingTable = { by: 'queries' | 'pages'; rows: BingListed[]; total: number; page: number; page_size: number; compared: boolean }
export type BingDetail = { name: string; page_id: string | null; page_address?: string | null; now: Numbers | null; points: ChartPoint[]; rows: { name: string; now: Numbers; page_id: string | null; page_address?: string | null }[] }

/** Crawling and links as Bing gave them (decision 0182). Null is what Bing left out. */
export type BingCrawlDay = { day: string; in_index: number | null; in_links: number | null; crawled: number | null; errors: number | null }
export type BingCrawl = { note: string; given: Record<string, number>;
  days: BingCrawlDay[]
  totals: Record<'crawled' | 'errors' | 'code_2xx' | 'code_301' | 'code_302' | 'code_4xx' | 'code_5xx' | 'other_codes' | 'blocked_by_robots' | 'dns_failures' | 'timeouts', number | null>
  latest: BingCrawlDay | null
  sitemaps: { url: string; parent: string; status: string; url_count: number | null; last_crawled: string | null }[]
}
export type BingIssue = { address: string; http_code: number | null; issues: string[]; in_links: number | null; first_seen: string; page_id: string | null; page_address?: string | null }
export type BingIssues = { note: string; rows: BingIssue[]; total: number; page: number; page_size: number }
export type BingLinks = { note: string; rows: { address: string; count: number; page_id: string | null; page_address?: string | null }[]; total: number; page: number; page_size: number }
export type BingSources = { rows: { source: string; anchor: string; first_seen: string; last_seen: string }[]; total: number }

/** Bing beside Google (decision 0183). */
export type BingOnPage = { bing: { start: string; end: string; now: Numbers | null; searches: { query: string; now: Numbers }[] } | null }
export type BingBesideRow = { query: string; bing: Numbers; google: Numbers }
export type BingBeside = { start: string; end: string; google: boolean; note: string; notes: string[]; compared: number; bing_only: number; bing: BingBesideRow[]; bing_total: number; other: BingBesideRow[]; other_total: number }

// --- alerts (decision 0212) ---
export type AlertSeverity = 'look' | 'watch' | 'good'
export type AlertStatus = 'open' | 'resolved' | 'dismissed' | 'snoozed'
/** `unit` is empty, `%`, or `position`, where up is worse. Null for what isn't known. */
/** `better` is empty when the check doesn’t say which way is. */
export type AlertFigure = { name: string; now: number | null; before: number | null; unit: string; better: '' | 'more' | 'less' }
export type AlertRow = {
  id: string
  site: string
  check: string
  severity: AlertSeverity
  status: AlertStatus
  title: string
  what: string
  figure: AlertFigure | null
  /** The day it began in the data, the day it was first found in, and the newest. For most checks the first two are the same. */
  began: string | null
  since: string | null
  day: string | null
  created: string
  changed: string
  /** Empty when it changed by itself. */
  changed_by: string
  snoozed_until: string | null
  /** The check no longer finds it. */
  over: boolean
  returned: number
  /** The first few pages or searches behind it, and how many there are. */
  names: string[]
  kind: AlertItem['kind'] | ''
  items_total: number
}
export type AlertList = {
  rows: AlertRow[]
  total: number
  page: number
  page_size: number
  counts: Record<AlertStatus, number>
  checks: Record<string, string>
  /** For one site, the newest day answered for. */
  checked: string | null
  /** The checks that can't answer yet. */
  waiting: { site: string; title: string; why: string }[]
}
/** An alert someone set up (decision 0213): a figure, some filters, and a change or a limit. */
export type OwnFilter = { on: 'page' | 'query' | 'country' | 'device'; operator: 'contains' | 'not_contains' | 'equals' | 'not_equals' | 'starts_with'; value: string }
export type OwnRule = {
  metric: 'clicks' | 'impressions' | 'ctr' | 'position'
  filters: OwnFilter[]
  days: 1 | 7 | 14 | 28 | 91
  /** For a position, `fell` is worse, which is a higher number. */
  test: 'fell' | 'rose' | 'under' | 'over'
  amount: number
  unit: 'percent' | 'number'
  against: 'before' | 'last_year'
  least: number
}
export type OwnIn = { name: string; severity: AlertSeverity; on: boolean; rule: OwnRule }
/** With its rule in words, and its alert while there is one that isn't over. */
export type OwnAlert = Omit<OwnIn, 'rule'> & { id: string; /** Null when it can't be read, and has to be set again. */ rule: OwnRule | null; sentence: string; alert: string | null }
/** What it would have found in the last 90 days. */
export type OwnTried = {
  sentence: string
  unit: string
  times: { first: string; last: string }[]
  days: { day: string; now: number | null; before: number | null; /** Null when some of the days it needs aren't known. */ holds: boolean | null }[]
  unknown: number
  /** Nothing at all matches the filters. */
  empty: boolean
  notes: string[]
}
/** Somewhere alerts go (decision 0214): one person's email, a Slack channel or a webhook. */
export type PlaceIn = {
  all_sites: boolean
  kind: 'email' | 'slack' | 'webhook'
  person: string | null
  webhook: string | null
  name: string
  levels: AlertSeverity[]
  on: boolean
  when: 'now' | 'daily' | 'weekly'
  hour: number
  /** From Monday as 0. */
  weekday: number
  zone: string
  /** A summary of each week, on that day at that hour. */
  digest: boolean
}
export type AlertPlace = PlaceIn & {
  id: string
  /** The person's email, what the Slack address is called, or the webhook's address. */
  title: string
  sent: string | null
  /** Why nothing goes there now, or why the last message didn't. */
  problem: string
}
export type AlertPlaces = { places: AlertPlace[]; people: { id: string; email: string }[]; webhooks: { id: string; url: string }[]; mail: boolean }
export type AlertItem = { kind: 'page' | 'search' | 'other'; name: string; figures: AlertFigure[]; page: SitePageRow | null }
export type AlertSeries = { name: string; unit: string; points: { day: string; value: number | null }[] }
export type AlertDetail = AlertRow & { figures: AlertFigure[]; items: AlertItem[]; series: AlertSeries | null; notes: string[]; about: string; check_title: string; cost: number; cost_paid: number }
export type AlertCount = { site: string; look: number; watch: number; good: number }
export type AlertLimit = { name: string; title: string; value: number; usual: number; least: number | null; most: number | null; whole: boolean }
export type AlertCheck = { name: string; title: string; about: string; source: string; on: boolean; limits: AlertLimit[]; unsure: string; day: string | null }

/** What kind of change is marked on a chart (decision 0170). */
export type MarkKind = 'note' | 'send' | 'update' | 'page' | 'test' | 'move'
export type NamedPage = { id: string | null; title: string; address: string }
export type Mark = {
  kind: MarkKind
  id: string
  /** Days as Google counts them. Without an end it is still going on. */
  start: string
  end: string | null
  title: string
  whole_site: boolean
  pages: NamedPage[]
  at: string | null
  by: string
  brief: string | null
  revision: number | null
  score: number | null
}
export type MarkList = { marks: Mark[] }
/** A change to some pages whose effect on clicks is measured (decision 0173). */
export type SeoTest = {
  id: string
  name: string
  changed: string
  weeks: number
  /** The last day of figures it waits for, and whether there are any for it. */
  ready: string
  over: boolean
  pages: NamedPage[]
  by: string
  brief: string | null
  revision: number | null
  score: number | null
  score_before: number | null
}
/** An old address that is one page with a new one, or that someone took apart from it. */
export type Move = { id: string; old: string; page: NamedPage; how: 'redirect' | 'person'; day: string | null; by: string; apart: boolean }
export type MoveList = { rows: Move[]; total: number; page: number; page_size: number }
export type Joined = { joined: number; problems: { old: string; new: string; why: string }[]; /** Joined, but the site doesn't cover the old address, so it adds no figures. */ outside: number }
export type SeoTestList = { rows: SeoTest[]; total: number; page: number; page_size: number }
export type SeoTestPages = { page: NamedPage; now: Numbers; before: Numbers }[]
export type SeoTestResult = {
  state: 'early' | 'missing' | 'gone' | 'few' | 'short' | 'alone' | 'up' | 'down' | 'none'
  before: DayRange
  after: DayRange
  /** Parts of what clicks would have been: 0.1 is a tenth more. */
  low: number | null
  high: number | null
  similar_change: number | null
  weeks: number
  now: Numbers | null
  was: Numbers | null
  pages: SeoTestPages
  similar: SeoTestPages
  /** Tested pages left out, with too few weeks of figures before the change. */
  young: { id: string; title: string; address: string }[]
  /** Days Google gave no more rows, so its smallest pages may be missing. */
  cut_short: number
  unread: number
  updates: string[]
  changes: { day: string; page: NamedPage }[]
}
export type SeoTestOffer = { site: string; send: string; day: string; page: NamedPage }
export type PageChangePart = 'blocked' | 'status' | 'redirect' | 'address' | 'title' | 'description' | 'headings' | 'text' | 'links' | 'canonical' | 'robots'
/** One time a page was different from the read before (decision 0172). */
export type PageChange = {
  id: string
  page: NamedPage
  /** When it was first read like this, and when it was last read as before. */
  found: string
  since: string | null
  changed: PageChangePart[]
  status: number | null
  redirect: string
  blocked: boolean
  words: number | null
  words_before: number | null
}
export type PageChangeList = { rows: PageChange[]; total: number; page: number; page_size: number; recorded: number }
/** What a page said. Null is what isn't known. */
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
export type PageChangeDetail = PageChange & { was: PageSaid; now: PageSaid }
export type Rereading = { on: boolean; pages: number; paid: number; ready: boolean; reading: boolean; last: string | null; next: string | null }
/** One of Google's search updates, and what the site's clicks did around it (decision 0171). */
export type SearchUpdate = {
  id: string
  name: string
  link: string
  announced: string | null
  start: string | null
  end: string | null
  source: 'web' | 'discover'
  state: 'announced' | 'running' | 'early' | 'missing' | 'few' | 'short' | 'none' | 'up' | 'down'
  ready: string | null
  before: DayRange | null
  after: DayRange | null
  clicks_before: number | null
  clicks_after: number | null
  /** As a part of the clicks before: -0.1 is a tenth fewer. */
  change: number | null
  ordinary: { low: number; high: number; count: number } | null
  also: string[]
}
/** `on` is false when the install doesn't read Google's list. */
export type SearchUpdates = { updates: SearchUpdate[]; read: string | null; failed: boolean; on: boolean }
export type ChangeList = { rows: Mark[]; total: number; kinds: Record<MarkKind, number>; page: number; page_size: number }

/** A box of a site's Overview, as one person arranged it (decision 0226). No boxes: they haven't. */
export type OverviewBox = { name: string; shown: boolean }
export type OverviewLayout = { boxes: OverviewBox[] }
