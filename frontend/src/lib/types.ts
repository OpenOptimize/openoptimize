import type { AiPageParts, AiTick, AiWeights, Brief, Weights } from '@openoptimize/scorer'
import type { JSONContent } from '@tiptap/react'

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
/** An account Google couldn't be asked through. */
export type GoogleProblem = { email: string; problem: 'reconnect' | 'keys' | 'api-off' | 'unreachable' }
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
export type AnalyticsSummary = { first: string | null; last: string | null; sessions: number; nowhere: number }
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
/** What Google Analytics' figures beside search are, and lack (decision 0144). `missing` is in days. */
export type VisitsAbout = { measures: VisitMeasure[]; currency: string; revenue_unknown: '' | 'hidden' | 'currencies'; missing: number; compared: boolean }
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
    /** Google gives this split apart, and it isn't in. */
    absent: boolean
    /** A filter needs queries by name, and Google names only some. */
    rare_left_out: boolean
  } | null
}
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
export type AiReads = { rows: AiRead[]; total: number; steps: Record<AiStep, number> | null; visits: { state: 'none' | 'absent' | 'held'; complete: boolean; missing: number; sampled: number; held_back: number; rolled_up: number; sessions: number; pages: number }; page: number; page_size: number }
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
export type CrawlerLog = { on: boolean; path: string; address: string; public: boolean; secret: string; received_at: string | null; received: LogCounts | null; first_kept_at: string | null; kept_at: string | null; lost: number; uploads: LogFile[] }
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
/** The same on the very dates of a Search Console chart, for the site or one page (decision 0144). */
export type VisitsBeside = Omit<PageVisits, 'period' | 'before_period' | 'now'> & {
  connected: boolean
  now: Visits | null
  changing: VisitDay[]
  revenue_unknown: '' | 'hidden' | 'currencies'
  /** Days of the period with no figures. */
  missing: number
}
/** What kind of change is marked on a chart (decision 0170). */
export type MarkKind = 'note' | 'send'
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
export type ChangeList = { rows: Mark[]; total: number; kinds: Record<MarkKind, number>; page: number; page_size: number }
