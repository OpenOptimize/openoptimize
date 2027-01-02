// A stand-in for the Django API, answered inside the browser so the tests need no server,
// no database and no search keys. Every request the app makes must be answered here: one that
// is not is recorded, and the test fails, so a new call cannot quietly reach a real backend.
import { ANSWERS, QUOTES } from './ai-answers.ts'
import { day, detail } from './alerts-data.ts'
import type { BrowserContext, Route } from '@playwright/test'
import type { Brief, Term, Tier } from '../../packages/scorer/src/index.ts'
import type { LinksData } from '../src/lib/links.ts'
import type { AboutProperty, AiCheck, AiPage, AlertCheck, AlertDetail, AlertPlace, AlertPlaces, AlertRow, AlertStatus, AnalyticsAvailable, AnalyticsProperty, AnalyticsSummary, AnalyticsWarning, AnonymizedQueries, Automation, BingBeside, BingCrawl, BingDetail, BingFound, BingIssues, BingKept, BingKey, BingLinks, BingOnPage, BingPerformance, BingSite, BingSources, BingTable, BingWarning, BrandPreview, BrandSplit, BrandWords, BriefFull, BriefPage, BriefRow, Cost, DoneInfo, FoundPage, FoundPost, FoundWordPress, GoogleAccount, GoogleAfter, GoogleStatus, Group, GroupFigures, GroupPreview, GroupSuggestion, Guest, IdeaList, KeptAnalytics, KeptHistory, ListedPost, Meta, MyBrief, OpportunityList, OptimizeCost, OwnAlert, OwnIn, OwnRule, OwnTried, People, Performance, PerformanceList, PerformanceTable, PlaceIn, PropertiesBody, Publication, PublishConnection, PublishConnections, QueryDetail, Restored, Role, SavedFilter, SearchFigures, SearchProperties, SearchProperty, SearchWarning, SeenPost, SendAhead, SendAttempt, SendChoice, SendingInfo, SentPost, Session, SharedBrief, ShareLink, Site, SiteAnalytics, SiteGroupDetail, SitePageDetail, SitePageList, Sites, SiteSearchConsole, SiteSummary, SiteTerm, UnmatchedAddresses, UnsavedKept, Usage, VersionFull, VersionRow, WorkspaceAnalytics, WorkspaceExport, WorkspaceExports, WorkspaceProperties, WorkspaceSettings } from '../src/lib/types.ts'
import type { ChartPoint, Linkers, PageLinks, ReportAnswer, ReportDays, ReportList, ReportStack, SavedReport } from '../src/lib/types.ts'
import type { IndexChecking, IndexDetail, IndexSitemaps, VitalsList, VitalsPage, VitalsStanding, IndexList } from '../src/lib/types.ts'
import type { AcrossSites, AllSites, Attention, GroupOfSites, MoveReport, OverviewLayout, SiteChoice, SiteMove } from '../src/lib/types.ts'
import type { AiReads, AtCloudflare, Crawled, CrawledAddresses, CrawlerLog, CrawlersConnected, LogFile, MissedPages, OneCrawled, PageVisits, UnknownAddresses, VisitList, VisitScreen, VisitTable, VisitsBeside } from '../src/lib/types.ts'
import type { NotFoundList } from '../src/lib/types.ts'
import type { ChangeList, Mark, MarkKind, MarkList, NamedPage } from '../src/lib/types.ts'
import type { Joined, Move, MoveList, PageChangeDetail, PageChangeList, Rereading, SearchUpdates, SeoTest, SeoTestList, SeoTestOffer, SeoTestResult } from '../src/lib/types.ts'
import type { Brand, LinkEmail, ReportSeen, ReportSetup, SharedChart, SharedTable, SharedView, SiteLink, SiteLinks, SiteReport, SiteReports } from '../src/lib/types.ts'

const WHEN = '2026-12-01T00:00:00Z'
export const BRIEF_ID = 'b0000000-0000-4000-8000-000000000001'

const TIERS: Tier[] = ['essential', 'important', 'nice', 'longtail']

/** A long brief: enough terms that the list runs well past a phone screen. */
export function longBrief(termCount = 80): Brief {
  const terms: Term[] = Array.from({ length: termCount }, (_, i) => {
    const word = `gutter term ${i + 1}`
    return {
      id: `term-${i + 1}`,
      term: word,
      variants: [word],
      tier: TIERS[i % TIERS.length]!,
      weight: 1,
      min: 1,
      max: 3,
      uses: [1, 2, 1],
      usedBy: 3,
      inHeadings: 0,
      signals: { prevalence: 1, headings: 0, specificity: 0.5, relevance: 0.5 },
    }
  })
  return {
    schema: 1,
    builder: 'test',
    keyword: 'how to clean gutters',
    keywordTokens: ['clean', 'gutters'],
    locale: { country: 'AU', language: 'en', device: 'desktop' },
    fetchedAt: WHEN,
    weights: { coverage: 0.65, usage: 0.1, structure: 0.25 },
    terms,
    checks: [
      { id: 'title', kind: 'keyword_in_title' },
      { id: 'subheadings', kind: 'min_subheadings', min: 2 },
    ],
    words: { min: 900, max: 3000, median: 1800 },
    competitors: [1, 2, 3].map((rank) => ({ rank, url: `https://site${rank}.example/`, domain: `site${rank}.example`, title: `Page ${rank}`, words: 1500, subheadings: 5, excluded: null, score: 60 })),
    questions: [],
  }
}

/** Facts AI answers repeated, as the builder stores them beside the brief. Long ones too, so a narrow panel must wrap them. */
export const FACTS = [
  { id: 'fact-1', text: 'Clean your gutters at least twice a year, in late autumn and again in spring.', samples: ['chat_gpt-1', 'perplexity-1', 'ai_overview'], sources: ['chat_gpt', 'perplexity', 'ai_overview'] },
  { id: 'fact-2', text: 'Use a sturdy ladder on firm, level ground and have someone hold it.', samples: ['claude-1', 'gemini-2'], sources: ['claude', 'gemini'] },
  { id: 'fact-3', text: 'Flush the downpipes with a garden hose to check the water drains.', samples: ['chat_gpt-2', 'ai_mode'], sources: ['chat_gpt', 'ai_mode'] },
  { id: 'fact-4', text: 'Wear gloves, because gutters hold sharp debris and droppings.', samples: ['perplexity-2', 'claude-3'], sources: ['perplexity', 'claude'] },
  { id: 'fact-5', text: 'Scoop the leaves out of the gutters by hand or with a small trowel.', samples: ['chat_gpt-1', 'chat_gpt-3', 'gemini-1', 'ai_mode'], sources: ['chat_gpt', 'gemini', 'ai_mode'], quotes: QUOTES },
  { id: 'fact-6', text: 'Start near the downpipe and work away from it.', samples: ['chat_gpt-2', 'gemini-2', 'ai_overview'], sources: ['chat_gpt', 'gemini', 'ai_overview'] },
  { id: 'fact-7', text: 'Bag the debris instead of dropping it on the garden.', samples: ['gemini-1', 'gemini-3'], sources: ['gemini'] },
  { id: 'fact-8', text: 'Fit a mesh guard to keep most leaves out.', samples: ['chat_gpt-3', 'gemini-3'], sources: ['chat_gpt', 'gemini'] },
  { id: 'fact-9', text: 'Check the brackets for rust while you are up there.', samples: ['chat_gpt-1', 'ai_mode'], sources: ['chat_gpt', 'ai_mode'] },
]
/** The labels a check gives those facts: some covered, one the draft disagrees with, the rest missing. */
export const TICKS: AiCheck['ticks'] = Object.fromEntries(FACTS.map((f, i) => [
  f.text,
  i === 5 ? { label: 'covered', quotes: ['Start at the downpipe and work along the gutter.'] }
    : i === 0 ? { label: 'contradicted', quotes: ['Start at the downpipe and work along the gutter.'] }
      : { label: 'missing', quotes: [] },
]))
const AI_PAGES: AiPage[] = [1, 2, 3].map((n) => ({ url: `https://site${n}.example/`, coverage: 0.5, opening: 0.5, quotable: 0.5 }))
const AI_SPLIT = { coverage: 70, opening: 20, quotable: 10 }
/** An earlier version of the draft. */
export function versionOf(id: string, at: Date, more: Partial<VersionFull> = {}): VersionFull {
  return {
    id, at: at.toISOString(), labels: [], by: 'Sam', link: false, via: 'app', words: 12, score: 18,
    doc: { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'How to clean gutters' }] }, paragraph(`The text of version ${id}.`)] },
    seo_title: '', description: '', slug: '', properties: { excerpt: '', featured: { mode: 'first', image: null, alt: '', resolved: null }, social: { title: '', description: '', image: { mode: 'featured', image: null, resolved: null } } } as VersionFull['properties'],
    facts_ticked: [], facts_missing: [], brief_changed: false, ...more,
  }
}
/** The token of a view-only share link of the brief. */
export const VIEW_TOKEN = 'view-only-token'

/** Two uploads the draft can show, and the one a test uploads. */
export const IMAGE_ONE = '11111111-1111-4111-8111-111111111111'
export const IMAGE_TWO = '22222222-2222-4222-8222-222222222222'
export const IMAGE_NEW = '33333333-3333-4333-8333-333333333333'
/** An upload that is no longer there, so its image cannot load. */
export const IMAGE_GONE = '44444444-4444-4444-8444-444444444444'
// A one-pixel PNG, so an image on the page loads from the test API.
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const picture = (id: string, alt: string) => ({ type: 'image', attrs: { src: `/api/uploads/${id}`, alt } })

const paragraph = (text: string) => ({ type: 'paragraph', content: [{ type: 'text', text }] })

function row(i: number): BriefRow {
  return {
    id: i === 1 ? BRIEF_ID : `b0000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    keyword: `how to clean gutters ${i}`,
    title: '',
    country: 'AU',
    language: 'en',
    device: 'desktop',
    status: 'ready',
    progress: '',
    error: '',
    target: 70,
    score: 40 + (i % 50),
    words: 1200,
    started: true,
    shared_with: i % 3 === 0 ? 'Alex Writer' : null,
    folder: null,
    tags: [],
    created: WHEN,
    updated: WHEN,
  }
}

/** Sets or puts back targets as the server does, keeping what the pages gave beside each. */
function withTargets(b: Brief, change: Record<string, number | { min: number; max: number } | null>): Brief {
  const { goal, ...words } = b.words
  const kinds = { subheadings: 'subheading_range', paragraphs: 'paragraph_range', images: 'image_range' } as const
  let checks = b.checks
  for (const [id, kind] of Object.entries(kinds)) {
    const wanted = change[id] as { min: number; max: number } | null | undefined
    if (wanted === undefined) continue
    const had = checks.find((c) => c.id === id) as { min: number; max: number; original?: { min: number; max: number } | null } | undefined
    const original = had ? (had.original === undefined ? { min: had.min, max: had.max } : had.original) : null
    const next = wanted ? { id, kind, ...wanted, original } : original && { id, kind, ...original }
    checks = [...checks.filter((c) => c.id !== id), ...(next ? [next] : [])]
  }
  const nextGoal = 'words' in change ? (change.words as number | null) : goal
  return { ...b, checks, words: { ...words, ...(nextGoal ? { goal: nextGoal } : {}) } }
}

function fullBrief(kept: Pick<MockApi, 'ticked' | 'unticked' | 'ignored' | 'check' | 'aiPages' | 'aiSplit' | 'bringIn'>, shape: (b: Brief) => Brief = (b) => b): BriefFull {
  return {
    ...row(1),
    keyword: 'how to clean gutters',
    data: { ...shape(longBrief()), ai: { facts: FACTS, samples: ANSWERS, failed: [{ id: 'gemini-4', error: 'Gave no answer' }], cost: 0 } } as Brief,
    draft: {
      doc: { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 }, content: [{ type: 'text', text: 'How to clean gutters' }] }, paragraph('Start at the downpipe and work along the gutter.')] },
      seo_title: '',
      description: '',
      revision: 3,
      score: 20,
      words: 9,
      scorer: 'test',
      updated: WHEN,
      facts_ticked: kept.ticked,
      facts_missing: kept.unticked,
      facts_ignored: kept.ignored,
      ai_check: kept.check,
    },
    also: [],
    found: [],
    pages: [],
    terms_added: [],
    max_upload_bytes: 5_000_000,
    // A long writer's brief, so the drawer has the most to fit above the terms.
    writer_brief: { doc: { type: 'doc', content: Array.from({ length: 30 }, (_, i) => paragraph(`Writer note ${i + 1}: keep it practical and plain.`)) }, revision: 1 },
    images: {},
    draft_images: [],
    ai_weights: kept.aiSplit,
    ai_pages: kept.aiPages,
    can_check: true,
    bring_in: kept.bringIn,
  }
}

export function shareLinks(count: number): ShareLink[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `l${i + 1}`,
    token: `token-${i + 1}`,
    label: `Writer ${i + 1}`,
    can_edit: true,
    can_edit_brief: i % 2 === 0,
    created: WHEN,
    revoked: null,
    last_used: i % 4 === 0 ? WHEN : null,
    made_by: 'Sam',
    brief_id: BRIEF_ID,
    keyword: `how to clean gutters ${i + 1}`,
  }))
}

const split = { coverage: 65, usage: 10, structure: 25 }

const cost = (search: number, answers: number, pages: number, calls: number, cached: number): Cost =>
  ({ total: Math.round((search + answers + pages) * 1e6) / 1e6, kinds: { search, answers, pages }, calls, cached })

/** A busy month: more briefs and people than a phone screen holds, one brief since deleted, a token. */
export function usage(): Usage {
  const briefs = Array.from({ length: 14 }, (_, i) => ({
    ...cost(0.002, i % 3 === 0 ? 0 : 0.0145 * (i + 1), 0.001 * i, 13 + i, i % 4),
    brief_id: i === 13 ? 'b0000000-0000-4000-8000-00000000dead' : row(i + 1).id,
    label: i === 13 ? 'how to replace a downpipe' : `how to clean gutters ${i + 1}`,
    exists: i !== 13,
  }))
  const people = [
    { ...cost(0.02, 0.9, 0.04, 120, 20), user_id: 'u1', token_id: null, label: 'Sam Owner' },
    { ...cost(0.006, 0.2, 0.01, 40, 2), user_id: 'u2', token_id: null, label: 'Person 2' },
    { ...cost(0.004, 0.1, 0, 22, 0), user_id: 'u1', token_id: 't1', label: 'API token “Publishing pipeline with a long name” (Sam Owner)' },
  ]
  return {
    workspace_id: 'w1',
    month: '2026-12',
    current_month: '2026-12',
    total: cost(0.03, 1.2, 0.05, 182, 22),
    briefs,
    people,
    google_units: 0,
    months: [{ month: '2026-11', total: 14.32 }, { month: '2026-10', total: 9.8 }, { month: '2026-09', total: 0.5 }],
    budget: { usd: 20, spent: 1.28, left: 18.72 },
    can_manage_budget: true,
  }
}

/** A connected WordPress, as the server lists it. */
export function connection(more: Partial<PublishConnection> = {}): PublishConnection {
  return {
    id: 'c1', name: 'Live site', site: { id: 's1', name: 'Example AU' }, address: 'https://example.com', site_title: 'Northern Rivers Plumbing',
    login: 'sam-editor', role: 'editor', is_admin: false, time_zone: 'Pacific/Auckland', who_publishes_live: 'members', tokens_publish_live: false, description_as_excerpt: false, seo_plugin_found: 'yoast', seo_plugin_override: '',
    connected_by: 'Sam', connected_at: WHEN, stopped: '', ...more,
  }
}

const POST_TYPES = [{ type: 'post', name: 'Posts', singular: 'Post', taxonomies: ['category', 'post_tag'], can_publish: true }, { type: 'page', name: 'Pages', singular: 'Page', taxonomies: [], can_publish: true }]
export function publication(connection: string, more: Partial<Publication> = {}): Publication {
  return { connection, settings: { post_type: 'post', status: 'draft', date: null, categories: [], tags: [] }, status_chosen: false, sending: false, progress: '', error: '', left_out: {}, asks: null, post: null, sent_at: null, ...more }
}

export class MockApi {
  /** The signed-in person's role in the workspace. */
  role: Role = 'owner'
  /** Whether the server has a Google language key. */
  languageReady = false
  links = shareLinks(20)
  briefs = Array.from({ length: 30 }, (_, i) => row(i + 1))
  /** When true, every draft save answers 503, as when the server is down. */
  failSaves = false
  /** Held back this long before a version's new name is answered. */
  nameDelay = 0
  /** Set to have every draft save refused with this. */
  refuseSaves: { status: number; detail: string } | null = null
  /** What was sent to be kept beside the draft, and how that is answered: null fails it. */
  unsaved: { doc: unknown; revision: number }[] = []
  unsavedAnswer: UnsavedKept | null = { id: 'mine', saved: false }
  /** Each change of terms asked for. */
  termsSent: { off: string[]; added: string[] }[] = []
  /** Held back this long before a change of terms is answered. */
  termsDelay = 0
  /** The pages the draft could link to, for someone signed in and through the shared link. Set to have them fail with this. */
  linkPages: LinksData = { state: 'no_site', site: null, read: 0, related: 0, targets: [], own: [], page: null, skipped: [] }
  linkPagesFail = ''
  /** Every page of the site that was read, for a search, and the searches made. */
  linkable: { address: string; title: string }[] = []
  pageSearches: string[] = []
  findDelay = 0
  findFails = false
  /** Set to have the server refuse a skip with this. */
  skipRefused = ''
  /** What was said of the brief's site and page, what each site's pages are, and every page of the one in use. */
  siteChoices: { site?: string | null; page?: string | null }[] = []
  siteRefused = ''
  linkPagesOf: Record<string, LinksData> = {}
  linkPagesAll: LinksData['targets'] = []
  /** How long the pages take to come, and a skip to be saved. The pages are as they were when asked for. */
  linkPagesDelay = 0
  skipDelay = 0
  /** Set to have the server refuse a change to the brief's own targets, with this message. */
  targetsRefused = ''
  /** How long the answer to each change of targets takes, in order. The change itself is made at once. */
  targetsDelays: number[] = []
  /** The target score someone changed the brief to, and how long the answer to that takes. */
  targetScore = 0
  targetScoreDelay = 0
  /** Paths of requests the app made that nothing here answers. */
  unhandled: string[] = []
  /** The draft's marked facts, as the server keeps them between reloads. */
  ticked: string[] = []
  /** The facts the writer says the check got wrong. */
  unticked: string[] = []
  /** The facts set aside. */
  ignored: string[] = []
  /** The last AI check, and what each press of the button sent. */
  check: AiCheck | null = null
  aiPages: AiPage[] | null = null
  aiSplit = { ...AI_SPLIT }
  checks: { revision: number }[] = []
  /** Set to have the next check fail with this. */
  checkError = ''
  /** Whether the first brief's draft is marked done, and who by, as the server keeps it. */
  done: DoneInfo | null = null
  /** Link ids ended through the API, in order. */
  ended: string[] = []
  /** Monthly budgets set through the API, in order. */
  budgets: (number | null)[] = []
  /** Every request that would change something, as "METHOD /path". */
  writes: string[] = []
  /** The workspace each write named in X-Workspace, in order. */
  shown: (string | null)[] = []
  /** The workspace's guests, and whether the brief is given to each. */
  guests: Guest[] = []
  /** The briefs given to the signed-in guest. */
  myBriefs: MyBrief[] = []
  /** What the shared link may do: write the draft, and change the instructions. */
  linkWrites = false
  linkInstructs = false
  /** The instructions as last saved, with the revision they are now at; served again on reload. */
  savedWriter: BriefFull['writer_brief'] | null = null
  /** The draft as last saved, with the revision it was saved over; served again on reload. */
  savedDraft: { doc: unknown; revision: number; slug?: string; properties?: PropertiesBody } | null = null
  /** When set, a draft save carrying a slug keeps the draft's old one and says why, as the server does for a slug it won't take. */
  slugRefusal: string | null = null
  /** When set, every draft save is answered with this 400, for a test of a save refused outright. */
  refuseDrafts: string | null = null
  /** Held back this long before a draft save is answered, so a test can change the page while one is on its way. */
  draftDelay = 0
  /** How many times the draft was sent. */
  draftSaves = 0
  /** The brief's earlier versions, newest first. */
  versions: VersionFull[] = []
  linksFilledBy: string | null = null
  /** Each restore asked for. */
  restores: { version: string; parts: string[]; revision: number }[] = []
  /** Someone else saved first, so a restore is refused. */
  restoreMoved = false
  /** The draft shows two images, and a test may upload a third. */
  withImages = false
  /** Blocks a test adds to the end of the draft. */
  blocks: Record<string, unknown>[] = []
  /** The host of the site the brief is written for, if it has one. */
  siteHost: string | null = null
  /** Set to turn down a read of a site's pages, a moment after it is asked for. */
  readRefused = ''
  /** What a view-only link shows of the page properties, as saved. */
  viewProperties: { excerpt: string; featured: { mode: 'first' | 'none' | 'chosen'; image: string | null; alt: string; resolved: null }; social: { title: string; description: string; image: { mode: 'featured' | 'chosen'; image: string | null; resolved: null } } } | null = null
  /** The slug a view-only link shows. */
  viewSlug = ''
  /** Exports asked for through the Settings screen. */
  exports: WorkspaceExport[] = []
  /** When set, the session is in this workspace, not the one the tab shows: writes get 412. */
  movedTo: string | null = null
  /** How many attempts to move the session back to this tab's workspace fail before one goes through. */
  failSwitches = 0
  /** Changes the first brief's built data before it is served, for a test that needs another shape. */
  shapeBrief: (b: Brief) => Brief = (b) => b
  /** When set, the first brief is waiting for its pages to be chosen from these results. */
  choosing: FoundPage[] | null = null
  /** The sites whose icon the server has, and how many times it first says it is still looking. */
  icons: string[] = []
  iconsLater = 0
  /** What else that brief says while its pages are being chosen, such as its related searches. */
  choosingWith: Partial<BriefFull> = {}
  /** Each choice of pages, or of more keywords, as sent. The brief is then building until a test says otherwise. */
  choices: { to: string; body: Record<string, unknown> }[] = []
  /** While true the first brief, and its share link, are still being built. */
  building = false
  /** What a building brief says it is doing. */
  progress = 'Reading the ranking pages'
  /** Why the first brief's build failed, when it did. */
  buildError = ''
  /** What was set on the first brief here: its instructions, folder and target. */
  setOnBrief: Partial<BriefFull> = {}
  /** The answer to a save of the instructions, when it is not to be kept. */
  refuseInstructions: { status: number; detail: string } | null = null
  folders: Group[] = []
  /** When true the first brief, and its share link, are gone. */
  missing = false
  /** The signed-in workspace's name. */
  workspaceName = 'Test workspace'
  /** The workspace's sites, as the server keeps them. */
  sites: Site[] = []
  /** How many pages finding a site's pages turns up. */
  pagesFound = 0
  /** Where a site stands once reading its pages starts, and whether starting asks about the budget first. */
  readingAs: Partial<Site> = {}
  readOverBudget = false
  /** Addresses asked to read a site's pages, in order. */
  siteReads: string[] = []
  /** Bodies sent to add or change a site, in order. */
  siteCreates: unknown[] = []
  siteEdits: Record<string, unknown>[] = []
  /** Google as Settings → Sites sees it. With no keys, as most installs have, nothing connects. */
  google: GoogleStatus = {
    configured: false, redirect_uri: 'http://localhost:5173/api/google/callback', organisation_name: 'Test organization', accounts: [],
  }
  /** Status by reason when asked whether each connection still works. */
  googleCheck: GoogleAccount['problem'] = ''
  aboutProperty: AboutProperty = { home: 'https://www.example.com/', name: 'Example', country: 'AU', folders: [] }
  /** For those that differ. */
  aboutProperties: Record<string, AboutProperty> = {}
  workspaceProperties: WorkspaceProperties = { properties: [], problems: [] }
  workspaceAnalytics: WorkspaceAnalytics = { properties: [], problems: [] }
  /** Each site's Google Analytics properties, what the connected accounts can read, and the last 28 days. */
  analytics: Record<string, AnalyticsProperty[]> = {}
  analyticsAvailable: AnalyticsAvailable = { properties: [], problems: [] }
  analyticsKept: KeptAnalytics[] = []
  analyticsWarnings: AnalyticsWarning[] = []
  analyticsSummary: AnalyticsSummary = { first: null, last: null, sessions: 0, nowhere: 0, missing: 0 }
  /** Whether Google was told a connection ended. */
  googleEnded: 'ended' | 'shared' | 'untold' = 'ended'
  /** What disconnecting any account would do. */
  googleAfter: GoogleAfter = { stays: false, properties: [] }
  /** Each site's Search Console properties, and what the connected account can read. */
  searchConsole: Record<string, SearchProperty[]> = {}
  // Until a test gives figures, nothing sends a site's crawlers.
  crawled: Crawled | null = null
  crawledPages: CrawledAddresses = { rows: [], total: 0, page: 1, page_size: 50 }
  missedPages: MissedPages = { rows: [], total: 0, all: 0, page: 1, page_size: 50 }
  oneCrawled: OneCrawled = { address: '', row: null, search: null, cost: 0, cost_paid: 0, history: null }
  aiReads: AiReads = { rows: [], total: 0, steps: { read: 0, asked: 0, never: 0 }, visits: { state: 'none', complete: false, missing: 0, unfinished: 0, sampled: 0, held_back: 0, rolled_up: 0, sessions: 0, pages: 0 }, page: 1, page_size: 50 }
  unknownAddresses: UnknownAddresses = { rows: [], total: 0, page: 1, page_size: 50 }
  crawledAsked: Record<'top' | 'pages' | 'missed' | 'ai' | 'unknown' | 'one', Record<string, string>[]> = { top: [], pages: [], missed: [], ai: [], unknown: [], one: [] }
  /** Each token sent to connect or remove Cloudflare, what it ends in, and what goes wrong. */
  cloudflareTokens: string[] = []
  nextCloudflare: AtCloudflare = { zone: 'example.com', worker: 'openoptimize-crawlers-0123456789abcdef0123', routes: ['www.example.com/*'], fail_open: true, connected_at: '2026-12-20T10:00:00Z' }
  cloudflareFails = ''
  cloudflareNote = ''
  crawlerLog: CrawlerLog = { on: false, path: '', address: '', public: true, install: 'https://seo.example.com', install_public: true, cloudflare: null, secret: '', received_at: null, received: null, first_kept_at: null, kept_at: null, lost: 0, uploads: [] }
  nextLogFile: LogFile | null = null
  logFilesSent: { name: string; body: string }[] = []
  /** What a site's Pages screen shows, whatever is asked, and each thing asked. */
  sitePages: SitePageList = { rows: [], total: 0, all: 0, unread: 0, page: 1, page_size: 50, cost: 0.03, cost_paid: 0.005, scoring: null, search: null }
  sitePage: SitePageDetail = { points: [], searches: [] }
  /** A page's links in and out, whichever page is asked about. */
  pageLinks: PageLinks = { into: [], out: [], read: 0, listed: 0 }
  /** Pages that should link to whichever page or draft is asked about. */
  linkers: Linkers = { state: 'ready', matches: [], read: 0, listed: 0 }
  /** What was agreed to be scored: null pages is every one not scored yet. */
  /** The Search Console screen: what is above its table, each list, and one query. */
  /** Every alert there is, what was asked of them, and what was done with them. */
  alerts: AlertRow[] = []
  alertsAsked: Record<string, string>[] = []
  /** So many on a page of the list, and what marking is refused with. */
  alertsPage = 50
  alertsRefused = ''
  /** Where alerts go, what was sent to change it, and what a test says. */
  alertPlaces: AlertPlaces = { places: [], people: [], webhooks: [], mail: true }
  placesSent: (PlaceIn & { address: string })[] = []
  placeTested = ''
  /** Those people set up, the rules tried, and what trying one says. */
  ownAlerts: OwnAlert[] = []
  ownTried: OwnRule[] = []
  ownAnswer: OwnTried | string = 'There is no data from Search Console yet.'
  alertsMarked: { alerts: string[]; status: AlertStatus; until?: string }[] = []
  alertChecks: AlertCheck[] = []
  /** What an alert says beyond its row, for one the made-up details don't fit. */
  alertSays: Partial<AlertDetail> = {}
  alertChecksSent: { name: string; on: boolean; limits: Record<string, number> }[] = []
  opportunities: OpportunityList | null = null
  /** The Indexing screen, with what was asked of it. */
  vitals: { standing: VitalsStanding; list: VitalsList; page: VitalsPage } | null = null
  vitalsAsked: Record<string, string>[] = []
  indexing: { checking: IndexChecking; list: IndexList; detail: IndexDetail; sitemaps: IndexSitemaps } | null = null
  indexAsked: Record<string, string>[] = []
  indexChecked: string[][] = []
  savedFilters: SavedFilter[] = []
  siteGroups: SiteGroupDetail[] = []
  groupTags: { id: string; name: string }[] = []
  groupFigures: Partial<Record<'page' | 'query', GroupFigures>> = {}
  groupPreview: GroupPreview = { total: 0, rows: [] }
  groupSuggestions: GroupSuggestion[] = []
  groupsAsked: Record<string, string>[] = []
  brandWords: BrandWords = { words: [], never: [], suggested: ['Example'] }
  anonymizedQueries: AnonymizedQueries | null = null
  brandSplits: Partial<Record<'words' | 'google', BrandSplit>> = {}
  brandPreview: BrandPreview = { first: null, last: null, total: 0, clicks: 0, rows: [] }
  /** Long filters by id, as an address names them. */
  keptFilters: Record<string, string> = {}
  opportunitiesAsked: Record<string, string>[] = []
  /** What is marked on the charts and listed under Changes. */
  marks: Mark[] = []
  marksFail = false
  seoTests: SeoTest[] = []
  testResults: Record<string, SeoTestResult> = {}
  testsStarted: Record<string, unknown>[] = []
  moves: Move[] = []
  movesAsked: Record<string, unknown>[] = []
  /** Old addresses the server won't join, and why. */
  movesRefused: Record<string, string> = {}
  /** The update that could be tested, or null when there is none. */
  testOffer: SeoTestOffer | null = null
  pageChanges: PageChangeDetail[] = []
  pagesRecorded = 0
  rereading: Rereading = { on: false, pages: 0, paid: 0, ready: false, reading: false, last: null, next: null }
  searchUpdates: SearchUpdates = { updates: [], read: null, failed: false, on: true }
  marksAsked: Record<string, string>[] = []
  /** What the pages found by title or address are. */
  pageNames: (NamedPage & { id: string })[] = []
  dismissed: { pages: string[]; back: boolean }[] = []
  /** The Reports screen, one report's answer whatever is asked, and what was asked. */
  reports: ReportList | null = null
  reportChart: ReportStack | ReportDays | null = null
  report: ReportAnswer | null = null
  reportsAsked: Record<string, string>[] = []
  /** Searches followed for the whole site, what was sent to change them, and one's days. */
  followed: string[] = []
  followedSent: { searches: string[]; page?: string | null; address?: string; followed: boolean }[] = []
  followedDays: ChartPoint[] = []
  summary: SiteSummary = { pages: 0, scored: 0, search: null, now: null, before: null, opportunities: null }
  overviewLayout: OverviewLayout = { boxes: [] }
  allSites: AllSites = { dates: null, sites: [], choices: [], groups: [], total: null, moves: [], counting: false }
  move: MoveReport | null = null
  across: AcrossSites | null = null
  acrossAsked: Record<string, string>[] = []
  movesSent: [string, unknown][] = []
  /** Null for one that doesn't load. */
  attention: Attention | null = { problems: [], falls: [], seasonal: [] }
  attentionAsked = 0
  allSitesAsked: Record<string, string>[] = []
  ideas: IdeaList | null = null
  ideasAsked: Record<string, string>[] = []
  /** What was sent about ideas, and where. */
  ideasSent: [string, unknown][] = []
  optimized: { pages: string[]; agreed: number; writer?: string }[] = []
  optimizeCost: OptimizeCost = { to_build: 2, have_brief: 0, without_keyword: 0, cost: 0.06 }
  guestPeople = 0
  performance: Performance | null = null
  /** Links to a site's figures, what one can show, and each thing sent about them (decision 0232). */
  siteLinks: SiteLinks = { links: [], types: [], countries: [] }
  siteReports: SiteReports = { reports: [], sections: [], types: [], countries: [] }
  brand: Brand = { name: '', accent: '', logo: '', logo_light: false }
  /** Why links can't be emailed from here, or nothing. */
  cannotEmail = ''
  stopped: string[] = []
  /** What a report says, here and through a link. */
  reportSeen: ReportSeen | null = null
  /** Why a report says nothing now. */
  reportProblem = ''
  siteReportsSent: [string, string, unknown][] = []
  siteLinksSent: [string, string, unknown][] = []
  /** What a visitor with a link sees, and the password it takes. */
  view: SharedView | null = null
  viewPassword = ''
  viewScreens: Record<string, SharedChart | SharedTable> = {}
  viewAsked: [string, Record<string, string>][] = []
  performanceTables: Partial<Record<PerformanceList, PerformanceTable>> = {}
  queryDetail: QueryDetail | null = null
  performanceAsked: Record<string, string>[] = []
  visits: VisitScreen | null = null
  visitTables: Partial<Record<VisitList, VisitTable>> = {}
  pageVisits: PageVisits | null = null
  visitsAsked: Record<string, string>[] = []
  notFound: NotFoundList | null = null
  notFoundAsked: Record<string, string>[] = []
  /** Google Analytics beside a Search Console chart or page (decision 0144). */
  visitsBeside: VisitsBeside | null = null
  besideAsked: Record<string, string>[] = []
  visitTablesAsked: Record<string, string>[] = []
  tablesAsked: Record<string, string>[] = []
  scoresAsked: { pages: string[] | null; agreed: number }[] = []
  pagesAsked: Record<string, string>[] = []
  pageAsked: Record<string, string>[] = []
  /** What each new brief was asked for with, and the live page the brief brings in. */
  briefsAsked: unknown[] = []
  bringIn: string | null = null
  /** The address of each page an import was asked for, and why it fails. */
  imports: string[] = []
  importFails = ''
  /** What the imported page says of itself. */
  importSays: { title?: string; description?: string; slug?: string; social_title?: string; social_description?: string } = {}
  /** What is said on the sites' rows about imports that aren't working. */
  searchWarnings: SearchWarning[] = []
  /** What is held for properties no site uses, and why deleting it is refused. */
  searchKept: KeptHistory[] = []
  searchKeptRefusal: { status: number; detail: string } | null = null
  searchJoining = false
  searchFigures: SearchFigures = { first: null, last: null, clicks: 0, impressions: 0 }
  searchUnmatched: UnmatchedAddresses = { total: 0, outside: 0, rows: [] }
  searchAvailable: SearchProperties = { properties: [], problems: [] }
  /** The workspace's access tokens and webhooks, as Settings → API and webhooks lists them. */
  automation: Pick<Automation, 'tokens' | 'webhooks'> & { base_url?: string } = { tokens: [], webhooks: [] }
  /** Where the site puts posts, or nothing when it can't be told. */
  address = 'https://example.com/news/'
  /** The WordPress sites connected, as Settings → Integrations, by editing the site lists them, and what was sent to change them. */
  connections: PublishConnection[] = []
  /** How sending the draft stands, and what each press of Send leads to, one step for each time it is asked. */
  publications: Publication[] = []
  /** What is on the site already for this draft, and what a search there lists. */
  found: FoundPost | null = null
  cameFrom = ''
  /** Whether the site can't be looked through, or the request to do it fails. */
  unchecked: boolean | 'fails' = false
  unread: SeenPost | null = null
  sitePosts: ListedPost[] = []
  sends: Partial<Publication>[] = []
  /** What else is said of each connection, what a viewer sees, the history, and the site's own lists. */
  choice: Partial<SendChoice> = {}
  seen: SendingInfo['seen'] = []
  attempts: SendAttempt[] = []
  terms: Record<'categories' | 'tags', SiteTerm[]> = { categories: [{ id: 3, name: 'Gutters' }, { id: 1, name: 'Uncategorised' }], tags: [{ id: 7, name: 'Leaves' }] }
  publishing: { method: string; path: string; body: Record<string, unknown> | null }[] = []
  /** Bing keys, the Bing site of each site, and what is kept or wrong (decision 0180). */
  bingKeys: BingKey[] = []
  bingFound: BingFound[] = []
  bingScreen: BingPerformance | null = null
  bingTable: BingTable | null = null
  bingOne: BingDetail | null = null
  bingCrawl: BingCrawl | null = null
  bingIssues: BingIssues | null = null
  bingLinks: BingLinks | null = null
  bingSources: BingSources | null = null
  bingOnPage: BingOnPage = { bing: null }
  bingBeside: BingBeside | null = null
  bingSites: Record<string, BingSite> = {}
  bingKept: BingKept[] = []
  bingWarnings: BingWarning[] = []
  /** Whether the WordPress found has an approval screen to send people to. */
  approves = true
  /** Whether it has one that this server's own address can't use. */
  approvalNeedsHttps = false
  /** The workspace's score split, as Settings → Scoring saves it. */
  split = { ...split }

  /**
   * Answers for every page in the browser context, popups included. Anything that would leave the
   * test's own Vite server (fonts, images, other sites) is refused and recorded, so it fails the test.
   */
  private keep(row: SearchProperty) {
    if (row.history) this.searchKept = [...this.searchKept, { ...row.history, id: row.id, site_url: row.site_url, name: row.site_url.replace('sc-domain:', ''), deleting: false }]
  }

  async install(context: BrowserContext, origin: string) {
    await context.route('**/*', (route) => {
      const url = new URL(route.request().url())
      if (url.origin !== origin) {
        this.unhandled.push(`${route.request().method()} ${url.origin}${url.pathname} (outside the test server)`)
        return route.abort('blockedbyclient')
      }
      if (url.pathname.startsWith('/api/')) return this.answer(route)
      return route.continue()
    })
    // Sockets too: only Vite's own reload socket may connect.
    const host = new URL(origin).host
    await context.routeWebSocket((url) => url.host !== host, (socket) => {
      this.unhandled.push(`WebSocket ${socket.url()} (outside the test server)`)
      return socket.close()
    })
  }

  private async answer(route: Route) {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/api/, '')
    const method = request.method()
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    if (method !== 'GET') {
      this.writes.push(`${method} ${path}`)
      this.shown.push(request.headers()['x-workspace'] ?? null)
    }
    if (method === 'POST' && path === '/session/workspace') {
      if (this.failSwitches > 0) {
        this.failSwitches -= 1
        return json({ detail: 'Couldn’t load this. Check your connection and try again.' }, 500)
      }
      this.movedTo = null
      return json({ setup_needed: false, user: { id: 'u1', email: 'owner@example.com', name: 'Sam Owner' }, workspace: { id: 'w1', name: this.workspaceName, role: this.role } } satisfies Session)
    }
    const named = request.headers()['x-workspace']
    const unbound = method === 'GET' && (path === '/session' || path === '/meta' || !named)
    if (this.movedTo && !unbound) return json({ detail: "This tab shows a different workspace from the one you're working in now." }, 412)

    if (method === 'GET' && path === '/session' && this.movedTo) {
      return json({ setup_needed: false, user: { id: 'u1', email: 'owner@example.com', name: 'Sam Owner' }, workspace: { id: this.movedTo, name: 'Other workspace', role: this.role } } satisfies Session)
    }
    if (method === 'GET' && path === '/session') {
      return json({ setup_needed: false, user: { id: 'u1', email: 'owner@example.com', name: 'Sam Owner' }, workspace: { id: 'w1', name: this.workspaceName, role: this.role } } satisfies Session)
    }
    if (method === 'GET' && path === '/meta') {
      return json({ builder: 'test', scorer: 'test', markets: [{ code: 'AU', name: 'Australia' }], search_ready: false, fallback_fetch_ready: false, language_ready: this.languageReady } satisfies Meta)
    }
    if (method === 'POST' && path === '/briefs') {
      this.briefsAsked.push(request.postDataJSON())
      return json(fullBrief(this, this.shapeBrief), 201)
    }
    if (method === 'GET' && path === '/briefs') {
      const doneRows = this.briefs.map((b) => (b.id === BRIEF_ID ? { ...b, done: this.done } : b))
      const wanted = url.searchParams.get('state') === 'done' ? doneRows.filter((b) => b.done) : doneRows
      const page: BriefPage = {
        items: wanted,
        total: wanted.length,
        page: 1,
        page_size: 50,
        counts: { all: this.briefs.length, building: 0, choosing: 0, ready: this.briefs.length, failed: 0, done: this.done ? 1 : 0 },
        stats: { briefs: this.briefs.length, at_target: 4, with_writer: 10, average_score: 61 },
      }
      return json(page)
    }
    if (method === 'GET' && (path === '/folders' || path === '/tags')) return json(path === '/folders' ? this.folders : [])
    if (method === 'GET' && path.endsWith('/site-icons')) {
      const waiting = this.iconsLater > 0
      if (waiting) this.iconsLater -= 1
      return json({ icons: waiting ? {} : Object.fromEntries(this.icons.map((host) => [host, `/api/site-icons/${host}`])), waiting })
    }
    if (method === 'GET' && path.startsWith('/site-icons/')) return route.fulfill({ contentType: 'image/png', body: PIXEL })
    if (method === 'POST' && path === `/briefs/${BRIEF_ID}/draft/import`) {
      this.imports.push((request.postDataJSON() as { url: string }).url)
      return json({ id: 'import-1', status: this.importFails ? 'failed' : 'done', progress: '', html: this.importFails ? null : '<h1>Our live page</h1><p>What it says now.</p>', ...this.importSays, error: this.importFails }, 202)
    }
    if (method === 'GET' && path === `/briefs/${BRIEF_ID}`) {
      if (this.missing) return json({ detail: 'Not found.' }, 404)
      // Not built yet, so there is no data.
      if (this.building) return json({ ...fullBrief(this), ...this.setOnBrief, status: 'building', progress: this.progress, data: null })
      if (this.buildError) return json({ ...fullBrief(this), ...this.setOnBrief, status: 'failed', error: this.buildError, data: null })
      const full = { ...fullBrief(this, this.shapeBrief), ...this.setOnBrief }
      const draft = { ...full.draft, done: this.done }
      if (this.bringIn) draft.doc = { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 } }] }
      if (this.withImages) draft.doc = { ...draft.doc, content: [...(draft.doc.content ?? []), picture(IMAGE_ONE, 'A gutter full of leaves'), picture(IMAGE_TWO, 'A clean downpipe')] }
      if (this.blocks.length) draft.doc = { ...draft.doc, content: [...(draft.doc.content ?? []), ...this.blocks] }
      const sent = this.savedDraft?.properties
      const saved = this.savedDraft
        ? {
            doc: this.savedDraft.doc,
            revision: this.savedDraft.revision + 1,
            slug: this.savedDraft.slug ?? '',
            ...(sent ? { properties: { excerpt: sent.excerpt, featured: { mode: sent.featured.mode, image: sent.featured.image ?? null, alt: sent.featured.alt, resolved: null }, social: { ...sent.social, image: { mode: sent.social.image.mode, image: sent.social.image.mode === 'chosen' ? sent.social.image.image : null, resolved: null } } } } : {}),
          }
        : {}
      const site = this.siteHost ? { id: 's1', name: 'Example', host: this.siteHost } : (this.setOnBrief.site ?? null)
      const images = this.withImages ? { [IMAGE_ONE]: `/api/uploads/${IMAGE_ONE}/key`, [IMAGE_TWO]: `/api/uploads/${IMAGE_TWO}/key` } : {}
      // A brief waiting for its pages has not been built yet: it has no data.
      const choosing = this.choosing ? { status: 'choosing', found: this.choosing, data: null, ...this.choosingWith } : {}
      return json({ ...full, ...(this.savedWriter ? { writer_brief: this.savedWriter } : {}), site, images, draft_images: this.withImages ? [IMAGE_ONE, IMAGE_TWO] : [], done: this.done, draft: { ...draft, ...saved }, ...choosing })
    }
    if (method === 'POST' && (path === `/briefs/${BRIEF_ID}/pages` || path === `/briefs/${BRIEF_ID}/also`)) {
      this.choices.push({ to: path.split('/').pop()!, body: request.postDataJSON() as Record<string, unknown> })
      this.building = true
      return json({ ...fullBrief(this), status: 'queued', data: null })
    }
    if (method === 'PUT' && path === `/briefs/${BRIEF_ID}/terms`) {
      const { off, added } = request.postDataJSON() as { off: string[]; added: string[] }
      this.termsSent.push({ off, added })
      const shape = this.shapeBrief
      this.shapeBrief = (b) => {
        const was = shape(b)
        // As the server does: every term back in its place, then the ones asked for taken out.
        const all = [...was.terms]
        for (const { at, ...t } of was.off ?? []) all.splice(at, 0, t)
        return { ...was, terms: all.filter((t) => !off.includes(t.term)), off: all.flatMap((t, at) => (off.includes(t.term) ? [{ ...t, at }] : [])) }
      }
      if (this.termsDelay) await new Promise((r) => setTimeout(r, this.termsDelay))
      return json(fullBrief(this, this.shapeBrief))
    }
    if (method === 'PATCH' && path === `/briefs/${BRIEF_ID}` && this.targetScoreDelay) {
      this.targetScore = (request.postDataJSON() as { target: number }).target
      const answer = { ...fullBrief(this), target: this.targetScore }
      await new Promise((r) => setTimeout(r, this.targetScoreDelay))
      return json(answer)
    }
    if (method === 'PATCH' && path === `/briefs/${BRIEF_ID}/targets`) {
      if (this.targetsRefused) return json({ detail: this.targetsRefused }, 400)
      const change = request.postDataJSON() as Record<string, number | { min: number; max: number } | null>
      const shape = this.shapeBrief
      this.shapeBrief = (b) => withTargets(shape(b), change)
      const answer = { ...fullBrief(this, this.shapeBrief), ...(this.targetScore ? { target: this.targetScore } : {}) }
      const delay = this.targetsDelays.shift()
      if (delay) await new Promise((r) => setTimeout(r, delay))
      return json(answer)
    }
    if (method === 'PUT' && path === `/briefs/${BRIEF_ID}/done`) {
      const { done } = request.postDataJSON() as { done: boolean }
      this.done = done ? { at: new Date().toISOString(), by: 'Sam Owner', edited_since: false } : null
      return json({ done: this.done })
    }
    if (method === 'PUT' && path === `/briefs/${BRIEF_ID}/draft/facts/ignored`) {
      const { facts, ignored } = request.postDataJSON() as { facts: string[]; ignored: boolean }
      this.ignored = [...this.ignored.filter((f) => !facts.includes(f)), ...(ignored ? facts : [])]
      return json({ facts_ignored: this.ignored })
    }
    if (method === 'PUT' && path === `/briefs/${BRIEF_ID}/draft/facts/choice`) {
      const { facts, choice } = request.postDataJSON() as { facts: string[]; choice: 'covered' | 'missing' | null }
      this.ticked = this.ticked.filter((f) => !facts.includes(f))
      this.unticked = this.unticked.filter((f) => !facts.includes(f))
      if (choice === 'covered') this.ticked.push(...facts)
      if (choice === 'missing') this.unticked.push(...facts)
      return json({ facts_ticked: this.ticked, facts_missing: this.unticked })
    }
    if (method === 'GET' && (path === `/briefs/${BRIEF_ID}/link-targets` || path === `/shared/${VIEW_TOKEN}/link-targets`)) {
      const then = this.linkPages
      if (this.linkPagesDelay) await new Promise((r) => setTimeout(r, this.linkPagesDelay))
      return this.linkPagesFail ? json({ detail: this.linkPagesFail }, 503) : json(then)
    }
    if (method === 'GET' && (path === `/briefs/${BRIEF_ID}/link-pages` || path === `/shared/${VIEW_TOKEN}/link-pages`)) {
      const asked = new URL(request.url()).searchParams.get('q') ?? ''
      this.pageSearches.push(asked)
      const any = new URL(request.url()).searchParams.get('any_word') === 'true'
      if (this.findDelay) await new Promise((r) => setTimeout(r, this.findDelay))
      if (this.findFails) return json({ detail: 'Down' }, 500)
      const words = asked.toLowerCase().split(/\s+/).filter(Boolean)
      const pages = words.length ? this.linkable.filter((p) => words[any ? 'some' : 'every']((w) => w.split('|').some((form) => `${p.title} ${p.address}`.toLowerCase().includes(form)))) : []
      return json({ pages: pages.slice(0, 20), more: pages.length > 20 })
    }
    if (method === 'PUT' && (path === `/briefs/${BRIEF_ID}/draft/links-skipped` || path === `/shared/${VIEW_TOKEN}/draft/links-skipped`)) {
      if (this.skipRefused) return json({ detail: this.skipRefused }, 409)
      const { address, skipped } = request.postDataJSON() as { address: string; skipped: boolean }
      if (this.skipDelay) await new Promise((r) => setTimeout(r, this.skipDelay))
      this.linkPages = { ...this.linkPages, skipped: [...this.linkPages.skipped.filter((a) => a !== address), ...(skipped ? [address] : [])] }
      return json({ skipped: this.linkPages.skipped })
    }
    if (method === 'POST' && path === `/briefs/${BRIEF_ID}/draft/check`) {
      this.checks.push(request.postDataJSON() as { revision: number })
      return json({ id: 'check-1', status: 'queued', progress: '', checked: false, error: '' }, 202)
    }
    if (method === 'GET' && path === `/briefs/${BRIEF_ID}/draft/check/check-1`) {
      if (this.checkError) return json({ id: 'check-1', status: 'failed', progress: '', checked: false, error: this.checkError })
      this.check = { ticks: TICKS, model: 'test', revision: this.checks.at(-1)!.revision, at: WHEN }
      this.aiPages = AI_PAGES
      return json({ id: 'check-1', status: 'done', progress: '', checked: true, error: '' })
    }
    if (method === 'GET' && path === `/shared/${VIEW_TOKEN}`) {
      if (this.missing) return json({ detail: 'Not found.' }, 404)
      if (this.building || this.choosing) {
        const { keyword, target, draft, writer_brief, max_upload_bytes } = fullBrief(this)
        return json({ keyword, country: 'AU', status: this.building ? 'building' : 'choosing', progress: this.building ? this.progress : '', target, can_edit: false, can_edit_brief: false, label: 'Client', data: null, draft, writer_brief, max_upload_bytes, images: {}, ai_weights: this.aiSplit, ai_pages: null } satisfies SharedBrief)
      }
      const full = { ...fullBrief(this, this.shapeBrief) }
      full.draft = { ...full.draft, done: this.done, slug: this.viewSlug, ...(this.viewProperties ? { properties: this.viewProperties } : {}) }
      const shared: SharedBrief = { keyword: full.keyword, country: 'AU', status: 'ready', progress: '', target: full.target, can_edit: this.linkWrites, can_edit_brief: this.linkInstructs, label: 'Client', data: full.data, draft: full.draft, writer_brief: this.savedWriter ?? full.writer_brief, max_upload_bytes: full.max_upload_bytes, images: {}, ai_weights: full.ai_weights, ai_pages: full.ai_pages }
      if (this.blocks.length) shared.draft = { ...shared.draft, doc: { ...full.draft.doc, content: [...(full.draft.doc.content ?? []), ...this.blocks] } }
      return json(shared)
    }
    const versions = `/briefs/${BRIEF_ID}/versions`
    if (path === versions || path.startsWith(`${versions}/`)) {
      const [, , , , id, what] = path.split('/')
      const sent = method === 'GET' ? {} : request.postDataJSON() as { name?: string; revision?: number; parts?: string[] }
      const row = ({ id, at, labels, by, link, via, words, score }: VersionFull): VersionRow => ({ id, at, labels, by, link, via, words, score })
      const named = (name: string) => ({ what: 'named' as const, name, by: 'Test', link: false, at: WHEN })
      if (method === 'GET' && !id) {
        const key = url.searchParams.get('key') === 'true'
        const before = this.versions.findIndex((v) => v.id === url.searchParams.get('before'))
        return json({ versions: this.versions.slice(before + 1).filter((v) => !key || v.labels.length).map(row), more: false, now: { at: WHEN, by: 'Sam', link: false, via: 'app', words: 9, score: 20 }, filled_by: this.linksFilledBy })
      }
      if (method === 'POST' && !id) {
        const made: VersionFull = { ...this.versions[0]!, id: 'named', labels: [named(sent.name!)] }
        this.versions = [made, ...this.versions]
        return json(row(made), 201)
      }
      const version = this.versions.find((v) => v.id === id)
      if (!version) return json({ detail: 'That version is no longer here' }, 404)
      if (method === 'GET') return json(version)
      if (what === 'name') {
        if (this.nameDelay) await new Promise((r) => setTimeout(r, this.nameDelay))
        version.labels = [...version.labels.filter((l) => l.what !== 'named'), ...(sent.name ? [named(sent.name)] : [])]
        return json(row(version))
      }
      this.restores.push({ version: id!, parts: sent.parts!, revision: sent.revision! })
      if (this.restoreMoved) return json({ detail: 'This draft was changed somewhere else. Reload to get the latest.' }, 409)
      const back: Restored = { ...fullBrief(this, this.shapeBrief).draft, doc: version.doc, seo_title: version.seo_title, description: version.description, slug: version.slug, properties: version.properties, revision: sent.revision! + 1, kept: this.versions.at(-1)!.id }
      return json(back)
    }
    if (method === 'POST' && (path === `/briefs/${BRIEF_ID}/draft/unsaved` || path === `/shared/${VIEW_TOKEN}/draft/unsaved`)) {
      if (!this.unsavedAnswer) return json({ detail: 'Offline' }, 503)
      this.unsaved.push(request.postDataJSON() as { doc: unknown; revision: number })
      return json(this.unsavedAnswer)
    }
    if (method === 'PUT' && (path === `/briefs/${BRIEF_ID}/draft` || path === `/shared/${VIEW_TOKEN}/draft`)) {
      if (this.refuseSaves) return json({ detail: this.refuseSaves.detail }, this.refuseSaves.status)
      if (this.failSaves) return json({ detail: 'Offline' }, 503)
      this.draftSaves += 1
      if (this.draftDelay) await new Promise((r) => setTimeout(r, this.draftDelay))
      if (this.refuseDrafts) return json({ detail: this.refuseDrafts }, 400)
      const sent = request.postDataJSON() as { doc: unknown; revision: number; slug?: string; properties?: PropertiesBody }
      const refused = this.slugRefusal !== null && sent.slug !== undefined
      const kept = refused ? this.savedDraft?.slug ?? '' : sent.slug
      this.savedDraft = { ...sent, ...(kept === undefined ? {} : { slug: kept }) }
      return json({ revision: sent.revision + 1, slug: kept ?? '', ...(refused ? { slug_note: this.slugRefusal } : {}), score: 20, words: 9, scorer: 'test', updated: WHEN })
    }
    if (method === 'GET' && path === `/shared/${VIEW_TOKEN}/uploads/${IMAGE_GONE}`) return json({ detail: 'Not found.' }, 404)
    if (method === 'GET' && path === `/uploads/${IMAGE_GONE}`) return json({ detail: 'Not found.' }, 404)
    if (method === 'GET' && /^\/uploads\/[0-9a-f-]{36}$/.test(path)) return route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL })
    if (method === 'POST' && path === `/briefs/${BRIEF_ID}/uploads`) {
      return json({ id: IMAGE_NEW, url: `/api/uploads/${IMAGE_NEW}`, outside: `/api/uploads/${IMAGE_NEW}/key`, name: 'header.png', kind: 'image/png', size: PIXEL.length }, 201)
    }
    if (method === 'PUT' && (path === `/briefs/${BRIEF_ID}/writer-brief` || path === `/shared/${VIEW_TOKEN}/writer-brief`)) {
      const { doc, revision } = request.postDataJSON() as BriefFull['writer_brief']
      if (this.refuseInstructions) return json({ detail: this.refuseInstructions.detail }, this.refuseInstructions.status)
      // Refused when saved over a copy that is no longer the latest, as the server does.
      const held = this.savedWriter ?? this.setOnBrief.writer_brief ?? fullBrief(this, this.shapeBrief).writer_brief
      if (revision !== held.revision) return json({ detail: 'The instructions were changed somewhere else. Reload to get the latest.' }, 409)
      this.savedWriter = { doc, revision: revision + 1 }
      this.setOnBrief.writer_brief = this.savedWriter
      return json({ revision: revision + 1 })
    }
    if (method === 'PATCH' && path === `/briefs/${BRIEF_ID}`) {
      const { folder, target, site, page } = request.postDataJSON() as { folder?: string | null; target?: number; site?: string | null; page?: string | null }
      if (site !== undefined || page !== undefined) this.siteChoices.push({ site, page })
      if (this.siteRefused) return json({ detail: this.siteRefused }, 400)
      if (site !== undefined) {
        const chosen = this.sites.find((s) => s.id === site)
        this.setOnBrief.site = chosen ? { id: chosen.id, name: chosen.name, host: new URL(chosen.home).hostname } : null
        this.linkPages = this.linkPagesOf[site ?? ''] ?? { state: chosen ? 'unread' : 'no_site', site: chosen ? { id: chosen.id, name: chosen.name, home: chosen.home } : null, read: 0, related: 0, targets: [], own: [], page: null, skipped: [] }
      }
      if (page !== undefined) this.linkPages = { ...this.linkPages, page, own: page ? [page] : [], targets: this.linkPagesAll.filter((t) => t.address !== page) }
      if (folder !== undefined) this.setOnBrief.folder = this.folders.find((f) => f.id === folder) ?? null
      if (target !== undefined) this.setOnBrief.target = target
      return json({ ...fullBrief(this), ...this.setOnBrief, status: this.building ? 'building' : 'ready' })
    }
    if (method === 'GET' && path === `/briefs/${BRIEF_ID}/links`) return json(this.links)
    if (method === 'GET' && path === `/briefs/${BRIEF_ID}/guests`) return json(this.guests)
    const guest = new RegExp(`^/briefs/${BRIEF_ID}/guests/([^/]+)$`).exec(path)
    if ((method === 'PUT' || method === 'DELETE') && guest) {
      this.guests = this.guests.map((g) => (g.id === guest[1] ? { ...g, assigned: method === 'PUT' } : g))
      return json(this.guests)
    }
    if (method === 'GET' && path === '/my-briefs') return json(this.myBriefs)
    if (method === 'GET' && path === '/workspace/exports') {
      return json({ workspace: this.workspaceName, workspace_id: 'w1', exports: this.exports, hours: 24 } satisfies WorkspaceExports)
    }
    if (method === 'POST' && path === '/workspace/exports') {
      const made: WorkspaceExport = { id: `x${this.exports.length + 1}`, status: 'queued', error: '', file_name: '', size: 0, created: '2026-12-20T01:00:00Z', finished: null, expires: null }
      this.exports = [made, ...this.exports]
      return json(made, 201)
    }
    if (method === 'GET' && path === '/links') return json(this.links)
    if (path === '/brand') {
      if (method === 'PUT') this.brand = { ...this.brand, ...(route.request().postDataJSON() as Partial<Brand>) }
      return json(this.brand)
    }
    if (path === '/site-links/email') return json({ why_not: this.cannotEmail })
    if (path === '/stop-emails') {
      const { token } = route.request().postDataJSON() as { token: string }
      this.stopped.push(token)
      return token === 'mail-token' ? route.fulfill({ status: 204 }) : json({ detail: 'That URL doesn’t work. Copy all of it from the email.' }, 404)
    }
    if (method === 'GET' && path === '/site-links') return json(this.siteLinks.links)
    if (method === 'GET' && /^\/sites\/[^/]+\/links$/.test(path)) return json(this.siteLinks)
    if (/^\/(sites\/[^/]+\/links|site-links\/[^/]+)$/.test(path)) {
      const sent = method === 'DELETE' ? null : (route.request().postDataJSON() as Pick<SiteLink, 'name' | 'shows' | 'ends'> & { password?: string; email?: Pick<LinkEmail, 'to' | 'every' | 'day'> | null })
      this.siteLinksSent.push([method, path, sent])
      const id = path.split('/')[2]!
      const was = this.siteLinks.links.find((l) => l.id === id)
      if (method === 'DELETE') {
        this.siteLinks.links = this.siteLinks.links.map((l) => (l.id === id ? { ...l, revoked: WHEN, token: null } : l))
        return route.fulfill({ status: 204 })
      }
      const { password, email, ...given } = sent!
      const made: SiteLink = { id: 'v-new', token: 'view-token', site_id: 's1', site: 'Example', made_by: 'Sam', created: WHEN, revoked: null, last_used: null, report_id: null, report: '', ...(was as Partial<SiteLink>), ...given, email: email === undefined ? (was?.email ?? null) : email && { ...email, next_on: '2027-01-04', sent_at: null, stopped: 0, trouble: '' }, has_password: password === undefined ? (was?.has_password ?? false) : password !== '' }
      this.siteLinks.links = [made, ...this.siteLinks.links.filter((l) => l !== was)]
      return json(made, was ? 200 : 201)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/site-reports$/.test(path)) return json(this.siteReports)
    if (/^\/(sites\/[^/]+\/site-reports|site-reports\/[^/]+)$/.test(path)) {
      const id = path.split('/')[2]!
      const was = this.siteReports.reports.find((r) => r.id === id)
      if (method === 'GET') return was ? json({ report: was, seen: this.reportSeen, problem: this.reportProblem }) : json({ detail: 'That report is no longer here.' }, 404)
      const sent = method === 'DELETE' ? null : (route.request().postDataJSON() as ReportSetup)
      this.siteReportsSent.push([method, path, sent])
      this.siteReports.reports = this.siteReports.reports.filter((r) => r !== was)
      if (!sent) return route.fulfill({ status: 204 })
      const made: SiteReport = { id: was?.id ?? 'r-new', site_id: 's1', kept_at: sent.fixed ? WHEN : null, made_by: 'Sam', updated: WHEN, links: was?.links ?? 0, ...sent }
      this.siteReports.reports = [made, ...this.siteReports.reports]
      return json(made, was ? 200 : 201)
    }
    if (path.startsWith('/view/')) {
      const [, , , what, id] = path.split('/')
      if (!this.view) return json({ detail: 'This link is no longer active' }, 404)
      if (what === 'unlock') {
        if ((route.request().postDataJSON() as { password: string }).password !== this.viewPassword) return json({ detail: 'That isn’t the password.' }, 403)
        this.viewPassword = ''
        return route.fulfill({ status: 204 })
      }
      this.viewAsked.push([id ?? what ?? '', Object.fromEntries(url.searchParams)])
      if (this.viewPassword) return what ? json({ detail: 'Enter the password for this link.' }, 403) : json({ locked: true, brand: null, report: false, site: '', home: '', screens: [], measures: [], type: '', country: '', device: '', only: [], period: null, before: null, dates: null, mark: true })
      if (what === 'site-icons') return json({ icons: {}, waiting: false })
      if (what === 'report') return this.reportSeen ? json(this.reportSeen) : json({ detail: 'This link doesn’t show that.' }, 404)
      if (what === 'screens') return this.viewScreens[id!] ? json(this.viewScreens[id!]) : json({ detail: 'This link doesn’t show that.' }, 404)
      return json(this.view)
    }
    const end = /^\/links\/([^/]+)$/.exec(path)
    if (method === 'DELETE' && end) {
      this.ended.push(end[1]!)
      this.links = this.links.filter((l) => l.id !== end[1])
      return route.fulfill({ status: 204 })
    }
    if (method === 'GET' && path === '/people') {
      const people: People = {
        can_manage: true,
        can_own: true,
        can_email: false,
        me: 'u1',
        my_role: 'owner',
        removed: [],
        members: Array.from({ length: 12 }, (_, i) => ({ id: i === 0 ? 'u1' : `u${i + 1}`, email: `person${i + 1}@example.com`, name: `Person ${i + 1}`, role: i === 0 ? 'owner' : i <= this.guestPeople ? 'guest' : 'member', joined: WHEN })),
        invites: [{ id: 'i1', email: 'invited@example.com', role: 'member', created: WHEN, expires: '2026-12-31T00:00:00Z' }],
      }
      return json(people)
    }
    if (method === 'GET' && path === '/usage') return json(usage())
    if (method === 'PUT' && path === '/usage/budget') {
      const asked = request.postDataJSON() as { usd: number | null }
      this.budgets.push(asked.usd)
      return json({ usd: asked.usd, spent: 1.28, left: asked.usd === null ? null : asked.usd - 1.28 })
    }
    if (method === 'GET' && path === `/briefs/${BRIEF_ID}/cost`) return json(cost(0.002, 0.0174, 0.003, 15, 2))
    if (method === 'GET' && path === '/google') return json(this.google)
    if (method === 'POST' && path === '/google/check') {
      for (const row of this.google.accounts) row.problem = this.googleCheck
      return json(this.google)
    }
    if (method === 'POST' && path === '/google/connect') {
      const { level } = request.postDataJSON() as { level: string }
      return json({ url: `https://accounts.google.com/o/oauth2/v2/auth?test_level=${level}` })
    }
    if (method === 'POST' && path === '/google/disconnect') {
      const { account } = request.postDataJSON() as { account: string }
      this.google = { ...this.google, accounts: this.google.accounts.filter((a) => a.id !== account) }
      return json({ ...this.google, ended: this.googleEnded })
    }
    if (method === 'GET' && /^\/google\/accounts\/[^/]+\/after$/.test(path)) return json(this.googleAfter)
    if (method === 'GET' && path === '/search-console/properties') return json(this.workspaceProperties)
    if (method === 'GET' && path === '/bing/keys') return json(this.bingKeys)
    if (method === 'GET' && this.bingScreen && path.endsWith('/bing/performance')) return json(this.bingScreen)
    if (method === 'GET' && this.bingTable && path.endsWith('/bing/performance/table')) return json(this.bingTable)
    if (method === 'GET' && this.bingOne && path.endsWith('/bing/performance/one')) return json(this.bingOne)
    if (method === 'GET' && this.bingCrawl && path.endsWith('/bing/crawl')) return json(this.bingCrawl)
    if (method === 'GET' && this.bingIssues && path.endsWith('/bing/crawl/issues')) return json(this.bingIssues)
    if (method === 'GET' && this.bingLinks && path.endsWith('/bing/links')) return json(this.bingLinks)
    if (method === 'GET' && this.bingSources && path.endsWith('/bing/links/one')) return json(this.bingSources)
    if (method === 'GET' && /\/bing\/pages\/[^/]+$/.test(path)) return json(this.bingOnPage)
    if (method === 'GET' && this.bingBeside && path.endsWith('/bing/beside')) return json(this.bingBeside)
    if (method === 'GET' && path === '/bing/sites') return json({ sites: this.bingFound, problems: {} })
    if (method === 'GET' && path === '/bing/linked') return json(Object.keys(this.bingSites))
    if (method === 'GET' && path === '/bing/kept') return json(this.bingKept)
    if (method === 'GET' && path === '/bing/warnings') return json(this.bingWarnings)
    const bingSite = /^\/sites\/([^/]+)\/bing$/.exec(path)?.[1]
    if (method === 'GET' && bingSite) return json({ keys: this.bingKeys.length > 0, kept: this.bingKept.length > 0, bing: this.bingSites[bingSite] ?? null })
    if (method === 'GET' && /^\/sites\/[^/]+\/bing\/available$/.test(path)) return json({ sites: this.bingFound, problems: {} })
    if (method === 'GET' && path === '/search-console/warnings') return json(this.searchWarnings)
    if (method === 'GET' && path === '/search-console/kept') return json(this.searchKept)
    if (method === 'GET' && path === '/search-console/sites') return json(Object.keys(this.searchConsole).filter((id) => this.searchConsole[id].length > 0))
    const erased = /^\/search-console\/kept\/([^/]+)\/delete$/.exec(path)
    if (erased) {
      if (this.searchKeptRefusal) return json({ detail: this.searchKeptRefusal.detail }, this.searchKeptRefusal.status)
      this.searchKept = this.searchKept.map((k) => (k.id === erased[1] ? { ...k, deleting: true } : k))
      return json(this.searchKept)
    }
    if (method === 'GET' && path === '/analytics/properties') return json(this.workspaceAnalytics)
    if (method === 'GET' && path === '/analytics/sites') return json(Object.keys(this.analytics).filter((id) => this.analytics[id].length > 0))
    if (method === 'GET' && path === '/analytics/kept') return json(this.analyticsKept)
    if (method === 'GET' && path === '/analytics/warnings') return json(this.analyticsWarnings)
    const forgotten = /^\/analytics\/kept\/([^/]+)\/delete$/.exec(path)
    if (forgotten) {
      this.analyticsKept = this.analyticsKept.map((k) => (k.id === forgotten[1] ? { ...k, deleting: true } : k))
      return json(this.analyticsKept)
    }
    const counted = /^\/sites\/([^/]+)\/analytics(\/\w+)?$/.exec(path)
    if (counted) {
      const [, id, tail] = counted
      if (tail === '/available') return json(this.analyticsAvailable)
      if (tail === '/summary') return json(this.analyticsSummary)
      const rows = (this.analytics[id] ??= [])
      if (method === 'PUT') {
        const { properties } = request.postDataJSON() as { properties: string[] }
        rows.filter((r) => r.history && r.shared === 0 && !properties.includes(r.number)).forEach((r) => {
          this.analyticsKept = [...this.analyticsKept, { ...r.history!, id: r.id, number: r.number, name: r.name, deleting: false }]
        })
        this.analytics[id] = properties.map((one) => rows.find((r) => r.number === one) ?? {
          id: `a${one}`, number: one, name: this.analyticsAvailable.properties.find((p) => p.number === one)?.name ?? one, zone: '', currency: '', status: 'queued', error: '', days_total: 0, days_done: 0, waiting_until: null, imported_at: null, by_itself: false, automatic: true, next_due: '2026-12-23T03:20:00Z', shared: 0, since: null, history: null, parts: [],
        })
      }
      if (tail === '/import') rows.forEach((r) => { r.status = 'queued' })
      if (tail === '/automatic') {
        const { property_id, on } = request.postDataJSON() as { property_id: string; on: boolean }
        rows.filter((r) => r.id === property_id).forEach((r) => { Object.assign(r, { automatic: on, next_due: on ? '2026-12-23T03:20:00Z' : null }) })
      }
      if (tail === '/stop') rows.forEach((r) => { r.status = 'stopped' })
      return json({ connected: this.google.accounts.some((a) => a.product === 'analytics'), kept: this.analyticsKept.length > 0, properties: this.analytics[id] } satisfies SiteAnalytics)
    }
    const searched = /^\/sites\/([^/]+)\/search-console(\/\w+)?$/.exec(path)
    if (searched) {
      const [, id, tail] = searched
      if (tail === '/figures') return json(this.searchFigures)
      if (tail === '/unmatched') {
        const from = Number(new URL(request.url()).searchParams.get('offset'))
        return json({ ...this.searchUnmatched, rows: this.searchUnmatched.rows.slice(from, from + 50) } satisfies UnmatchedAddresses)
      }
      if (tail === '/available') return json(this.searchAvailable)
      const rows = (this.searchConsole[id] ??= [])
      if (method === 'PUT') {
        const { properties } = request.postDataJSON() as { properties: { site_url: string }[] }
        rows.filter((r) => r.history && r.shared === 0 && !properties.some((p) => p.site_url === r.site_url)).forEach((r) => this.keep(r))
        this.searchConsole[id] = properties.map((p, n) => rows.find((r) => r.site_url === p.site_url) ?? {
          ...p, id: `p${n}`, status: 'idle', error: '', stage: 'web', parts: [], automatic: false, by_itself: false, next_due: null, shared: 0, days_total: 0, days_done: 0, waiting_until: null, final_until: null, imported_at: null, days: 0, first: null, last: null, capped: 0, short: 0, partial: 0, provisional: null, history: null,
        })
      }
      if (tail === '/import') rows.forEach((r) => { Object.assign(r, { status: 'queued', by_itself: false, automatic: true, next_due: '2026-12-23T03:20:00Z' }) })
      if (tail === '/automatic') {
        const { property_id, on } = request.postDataJSON() as { property_id: string; on: boolean }
        rows.filter((r) => r.id === property_id).forEach((r) => { Object.assign(r, { automatic: on, next_due: on ? '2026-12-23T03:20:00Z' : null }) })
      }
      if (tail === '/stop') rows.forEach((r) => { r.status = 'stopped' })
      return json({ connected: this.google.accounts.length > 0, joining: this.searchJoining, refreshing: false, kept: this.searchKept.length > 0, properties: this.searchConsole[id] } satisfies SiteSearchConsole)
    }
    const crawling = /^\/sites\/[^/]+\/crawlers(\/\w+)?$/.exec(path)
    if (method === 'GET' && crawling) {
      const list = (crawling[1]?.slice(1).replace('address', 'one') ?? 'top') as keyof MockApi['crawledAsked']
      this.crawledAsked[list].push(Object.fromEntries(url.searchParams))
      if (list === 'pages') return json(this.crawledPages)
      if (list === 'missed') return json(this.missedPages)
      if (list === 'ai') return json(this.aiReads)
      if (list === 'unknown') return json(this.unknownAddresses)
      if (list === 'one') return json(this.oneCrawled)
      return json(this.crawled ?? ({ state: 'none', dates: null, chart: null, crawlers: [], statuses: [], known: [], suspect: false, elsewhere: 0, lost: 0, counting: false, kept_at: null } satisfies Crawled))
    }
    const atCloudflare = /^\/sites\/[^/]+\/crawler-log\/cloudflare(\/remove)?$/.exec(path)
    if (atCloudflare) {
      if (request.method() === 'DELETE') {
        this.crawlerLog.cloudflare = null
        return json({ log: this.crawlerLog, note: '' } satisfies CrawlersConnected)
      }
      this.cloudflareTokens.push((request.postDataJSON() as { token: string }).token)
      if (this.cloudflareFails) return json({ detail: this.cloudflareFails }, 409)
      const log = this.crawlerLog
      if (atCloudflare[1]) log.cloudflare = null
      else Object.assign(log, { on: true, path: '/api/crawler-logs/log1', address: 'https://seo.example.com/api/crawler-logs/log1', secret: log.secret || 'made-up-secret-1', cloudflare: this.nextCloudflare })
      return json({ log, note: atCloudflare[1] ? '' : this.cloudflareNote } satisfies CrawlersConnected)
    }
    const logged = /^\/sites\/[^/]+\/crawler-log(\/\w+)?$/.exec(path)
    if (logged) {
      const log = this.crawlerLog
      if (method === 'PUT' && this.nextLogFile) {
        this.logFilesSent.push({ name: url.searchParams.get('name') ?? '', body: request.postData() ?? '' })
        log.uploads.unshift(this.nextLogFile)
        return json(this.nextLogFile, 201)
      }
      if (method === 'DELETE') Object.assign(log, { on: false, path: '', secret: '' })
      if (method === 'POST') Object.assign(log, { on: true, path: '/api/crawler-logs/log1', address: 'https://seo.example.com/api/crawler-logs/log1', secret: `made-up-secret-${logged[1] ? 2 : 1}` })
      return json(log)
    }
    const filters = /^\/sites\/[^/]+\/(saved|kept)-filters(?:\/([^/]+))?$/.exec(path)
    if (filters) {
      const [, kind, id] = filters
      const sent = (method === 'POST' || method === 'PATCH' ? request.postDataJSON() : {}) as Partial<SavedFilter>
      if (kind === 'kept') {
        if (method === 'GET') return json({ filters: this.keptFilters[id!] })
        const made = `kept-${Object.keys(this.keptFilters).length + 1}`
        this.keptFilters[made] = sent.filters!
        return json({ id: made }, 201)
      }
      if (method === 'POST') {
        const row: SavedFilter = { id: `saved-${this.savedFilters.length + 1}`, name: '', filters: '[]', shared: false, mine: true, can_change: true, ...sent }
        this.savedFilters.push(row)
        return json(row, 201)
      }
      if (method === 'PATCH') Object.assign(this.savedFilters.find((s) => s.id === id)!, sent)
      if (method === 'DELETE') this.savedFilters = this.savedFilters.filter((s) => s.id !== id)
      return method === 'DELETE' ? route.fulfill({ status: 204 }) : json(id ? this.savedFilters.find((s) => s.id === id) : this.savedFilters)
    }
    const group = /^\/sites\/[^/]+\/groups(?:\/([^/]+))?$/.exec(path)
    if (group) {
      const id = group[1]
      const sent = (method === 'POST' || method === 'PATCH' ? request.postDataJSON() : {}) as Partial<SiteGroupDetail>
      if (id === 'suggestions') return json(this.groupSuggestions.filter((s) => !this.siteGroups.some((g) => g.rules === s.rules)))
      if (id === 'preview') return json(this.groupPreview)
      if (id === 'figures') {
        this.groupsAsked.push(Object.fromEntries(url.searchParams))
        return json(this.groupFigures[url.searchParams.get('kind') as 'page' | 'query'] ?? { rows: [], search: null, missing: 0, missing_before: 0 })
      }
      if (method === 'GET' && !id) return json({ groups: this.siteGroups, tags: this.groupTags })
      if (method === 'POST') {
        const row: SiteGroupDetail = { id: `group-${this.siteGroups.length + 1}`, kind: 'page', name: '', priority: false, can_change: true, rules: '[]', added: [], removed: [], ...sent }
        this.siteGroups.push(row)
        return json(row, 201)
      }
      const row = this.siteGroups.find((g) => g.id === id)
      if (!row) return json({ detail: 'That group was deleted.' }, 404)
      if (method === 'PATCH') Object.assign(row, sent)
      if (method === 'DELETE') {
        this.siteGroups = this.siteGroups.filter((g) => g !== row)
        return route.fulfill({ status: 204 })
      }
      return json(row)
    }
    if (/^\/sites\/[^/]+\/brand-words$/.test(path)) {
      if (method === 'PUT') this.brandWords = { ...this.brandWords, ...(request.postDataJSON() as Partial<BrandWords>), suggested: [] }
      return json(this.brandWords)
    }
    if (path.endsWith('/brand-words/preview')) return json(this.brandPreview)
    if (path.endsWith('/performance/anonymized') && this.anonymizedQueries) return json(this.anonymizedQueries)
    const way = /\/performance\/brand\/(words|google)$/.exec(path)?.[1] as 'words' | 'google' | undefined
    if (way) return json(way === 'words' && !this.brandWords.words.length ? { by: way, branded: null, other: null, neither: null, since: null, missing: 0, why: 'Add what people call this site to tell its branded searches apart.' } satisfies BrandSplit : this.brandSplits[way])
    if (method === 'GET' && /^\/sites\/[^/]+\/pages$/.test(path)) {
      this.pagesAsked.push(Object.fromEntries(url.searchParams))
      return json(this.sitePages)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/pages\/[^/]+$/.test(path)) {
      this.pageAsked.push(Object.fromEntries(url.searchParams))
      return json(this.sitePage)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/pages\/[^/]+\/links$/.test(path)) return json(this.pageLinks)
    if (method === 'GET' && /\/linkers$/.test(path)) return json(this.linkers)
    // Until a test gives figures, no property is connected.
    if (method === 'GET' && /^\/sites\/[^/]+\/performance$/.test(path) && !this.performance) {
      return json({
        search: { state: 'connect', importing: false, days_done: 0, days_total: 0, problem: '', range: '', compare: '', spans: {}, first: null, last: null, empty: [], period: null, before: null, missing: null, partial: false },
        type: 'web', types: [], lists: [], position: true, countries: [], chart: null,
      } satisfies Performance)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/performance/.test(path) && this.performance) {
      const asked = Object.fromEntries(url.searchParams)
      if (path.endsWith('/query')) return json(this.queryDetail)
      if (path.endsWith('/table')) {
        this.tablesAsked.push(asked)
        return json(this.performanceTables[asked.by as PerformanceList])
      }
      this.performanceAsked.push(asked)
      const type = (asked.type ?? 'web') as Performance['type']
      const ai = type.endsWith('-ai')
      return json({ ...this.performance, type, position: !ai, lists: this.performance.lists.filter((l) => !ai || l !== 'queries') } satisfies Performance)
    }
    if (/^\/sites\/[^/]+\/not-found(\/titles)?$/.test(path) && this.notFound) {
      if (method === 'PUT') {
        const { titles } = request.postDataJSON() as { titles: string[] | null }
        Object.assign(this.notFound, { titles: titles ?? ['page not found'], usual: !titles })
        return json({ titles: this.notFound.titles, usual: this.notFound.usual })
      }
      this.notFoundAsked.push(Object.fromEntries(url.searchParams))
      return json(this.notFound)
    }
    const visits = method === 'GET' ? /^\/sites\/[^/]+\/visits(\/table|\/page|\/beside)?$/.exec(path) : null
    if (visits) {
      const asked = Object.fromEntries(url.searchParams)
      if (visits[1] === '/page') return json(this.pageVisits)
      if (visits[1] === '/beside') {
        this.besideAsked.push(asked)
        return json(this.visitsBeside ?? { connected: false })
      }
      if (visits[1] === '/table') {
        this.visitTablesAsked.push(asked)
        return json(this.visitTables[asked.by as VisitList])
      }
      this.visitsAsked.push(asked)
      if (this.visits) return json({ ...this.visits, ...(asked.cut && { lists: asked.cut === 'ai' && !asked.value ? ['ai', 'pages', 'dates'] : ['pages', 'dates'] }), ...(asked.cut === 'event' && { measures: ['key_events'] }) } satisfies VisitScreen)
      return json({
        search: { state: 'connect', importing: false, days_done: 0, days_total: 0, problem: '', range: '', compare: '', spans: {}, first: null, last: null, empty: [], period: null, before: null, missing: null, partial: false },
        lists: [], measures: [], currency: '', revenue_unknown: '', left_out: null, chart: null,
      } satisfies VisitScreen)
    }
    if (/^\/sites\/[^/]+\/web-vitals/.test(path) && this.vitals) {
      const { standing, list, page } = this.vitals
      if (path.endsWith('/automatic')) standing.on = standing.reading = (request.postDataJSON() as { on: boolean }).on
      if (path.endsWith('/again')) Object.assign(standing, { reading: true, problem: '' })
      if (path.endsWith('/pages')) {
        this.vitalsAsked.push(Object.fromEntries(url.searchParams))
        return json(list)
      }
      return json(/\/pages\/[^/]+$/.test(path) ? page : standing)
    }
    if (/^\/sites\/[^/]+\/google-index/.test(path) && this.indexing) {
      const { checking, list, detail, sitemaps } = this.indexing
      if (path.endsWith('/sitemaps')) {
        if (request.method() === 'POST') sitemaps.reading = true
        return json(sitemaps)
      }
      if (path.endsWith('/automatic')) checking.state = (request.postDataJSON() as { on: boolean }).on ? 'on' : 'off'
      if (path.endsWith('/check')) {
        const { pages } = request.postDataJSON() as { pages: string[] }
        this.indexChecked.push(pages)
        checking.now = { state: 'running', total: pages.length, done: 0, error: '' }
      }
      if (path.endsWith('/pages')) {
        this.indexAsked.push(Object.fromEntries(url.searchParams))
        return json(list)
      }
      if (/\/pages\/[^/]+$/.test(path)) return json(detail)
      return json(checking)
    }
    if (method === 'GET' && path === '/alerts/counts') {
      const open = (site: string, severity: string) => this.alerts.filter((a) => a.site === site && a.status === 'open' && a.severity === severity).length
      return json(this.sites.map(({ id }) => ({ site: id, look: open(id, 'look'), watch: open(id, 'watch'), good: open(id, 'good') })))
    }
    if (method === 'POST' && path === '/alerts/mark') {
      const said = route.request().postDataJSON() as MockApi['alertsMarked'][number]
      if (this.alertsRefused) return json({ detail: this.alertsRefused }, 500)
      this.alertsMarked.push(said)
      for (const a of this.alerts) if (said.alerts.includes(a.id)) Object.assign(a, { status: said.status, snoozed_until: said.until ?? null, changed_by: said.status === 'open' ? '' : 'Sam', changed: new Date().toISOString() })
      return json({ changed: said.alerts.length })
    }
    if (method === 'GET' && path === '/alerts') {
      const asked = Object.fromEntries(url.searchParams)
      this.alertsAsked.push(asked)
      const of = this.alerts.filter((a) => !asked.site || a.site === asked.site)
      const rows = of.filter((a) => a.status === asked.status && (!asked.severity || a.severity === asked.severity) && (!asked.check || a.check === asked.check))
      const size = this.alertsPage
      const at = Math.min(Number(asked.page ?? 1), Math.max(1, Math.ceil(rows.length / size)))
      const named = new Set(of.map((a) => a.check))
      const n = (status: AlertStatus) => of.filter((a) => a.status === status).length
      return json({
        rows: rows.slice((at - 1) * size, at * size), total: rows.length, page: at, page_size: size, counts: { open: n('open'), resolved: n('resolved'), dismissed: n('dismissed'), snoozed: n('snoozed') },
        checks: Object.fromEntries(this.alertChecks.filter((c) => named.has(c.name)).map((c) => [c.name, c.title])), checked: asked.site && this.alertChecks.length ? day(0) : null,
        waiting: this.alertChecks.filter((c) => c.on && c.unsure).map((c) => ({ site: asked.site ?? this.sites[0]!.id, title: c.title, why: c.unsure })),
      })
    }
    if (method === 'GET' && path.startsWith('/alerts/')) {
      const found = this.alerts.find((a) => path === `/alerts/${a.id}`)
      return found ? json({ ...detail(found), ...this.alertSays }) : json({ detail: 'That alert is gone.' }, 404)
    }
    const place = /^\/sites\/[^/]+\/alerts\/places(?:\/([^/]+))?(\/test)?$/.exec(path)
    if (place) {
      const all = this.alertPlaces
      if (method === 'GET') return json(all)
      if (place[2]) return json({ problem: this.placeTested })
      if (method === 'DELETE') {
        all.places = all.places.filter((p) => p.id !== place[1])
        return route.fulfill({ status: 204 })
      }
      const { address, ...said } = route.request().postDataJSON() as PlaceIn & { address: string }
      this.placesSent.push({ ...said, address })
      if (said.kind === 'slack' && address && !address.startsWith('https://hooks.slack.com/')) return json({ detail: 'That isn\'t a Slack URL. It starts with https://hooks.slack.com/' }, 400)
      const title = said.kind === 'email' ? all.people.find((p) => p.id === said.person)!.email : said.kind === 'webhook' ? all.webhooks.find((w) => w.id === said.webhook)!.url : said.name || 'Slack'
      const next: AlertPlace = { ...said, id: place[1] ?? `place-${all.places.length + 1}`, title, sent: null, problem: '' }
      all.places = place[1] ? all.places.map((p) => (p.id === place[1] ? next : p)) : [...all.places, next]
      return json(next, place[1] ? 200 : 201)
    }
    const own = /^\/sites\/[^/]+\/alerts\/own(?:\/(.+))?$/.exec(path)
    if (own) {
      if (method === 'GET') return json(this.ownAlerts)
      if (own[1] === 'try') {
        this.ownTried.push(route.request().postDataJSON() as OwnRule)
        return typeof this.ownAnswer === 'string' ? json({ detail: this.ownAnswer }, 400) : json(this.ownAnswer)
      }
      if (method === 'DELETE') {
        this.ownAlerts = this.ownAlerts.filter((o) => o.id !== own[1])
        return route.fulfill({ status: 204 })
      }
      const said = route.request().postDataJSON() as OwnIn
      const next: OwnAlert = { ...said, id: own[1] ?? `own-${this.ownAlerts.length + 1}`, sentence: `A rule about ${said.rule.metric}`, alert: this.ownAlerts.find((o) => o.id === own[1])?.alert ?? null }
      this.ownAlerts = own[1] ? this.ownAlerts.map((o) => (o.id === own[1] ? next : o)) : [...this.ownAlerts, next]
      return json(next, own[1] ? 200 : 201)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/alerts\/checks$/.test(path)) return json(this.alertChecks)
    if (method === 'PUT' && /^\/sites\/[^/]+\/alerts\/checks\//.test(path)) {
      const name = path.split('/').at(-1)!
      const said = route.request().postDataJSON() as { on: boolean; limits: Record<string, number> }
      this.alertChecksSent.push({ name, ...said })
      const check = this.alertChecks.find((c) => c.name === name)!
      Object.assign(check, { on: said.on, limits: check.limits.map((l) => ({ ...l, value: said.limits[l.name]! })) })
      return json(check)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/marks$/.test(path)) {
      const asked = Object.fromEntries(url.searchParams)
      this.marksAsked.push(asked)
      if (this.marksFail) return json({ detail: 'Something went wrong' }, 500)
      return json({ marks: this.marks.filter((m) => m.start <= asked.end! && (m.end ?? asked.start!) >= asked.start! && (!asked.page || m.whole_site || m.pages.some((p) => p.id === asked.page))) } satisfies MarkList)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/changes$/.test(path)) {
      const kind = url.searchParams.get('kind')
      const rows = this.marks.filter((m) => !kind || m.kind === kind)
      const of = (k: MarkKind) => this.marks.filter((m) => m.kind === k).length
      return json({ rows, total: rows.length, kinds: { note: of('note'), send: of('send'), update: of('update'), page: of('page'), test: of('test'), move: of('move') }, page: 1, page_size: 50 } satisfies ChangeList)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/page-changes$/.test(path)) {
      const [what, of] = [url.searchParams.get('what'), url.searchParams.get('page_id')]
      const rows = this.pageChanges.filter((c) => (!what || (c.changed as string[]).includes(what)) && (!of || c.page.id === of)).map(({ was: _was, now: _now, ...row }) => row)
      return json({ rows, total: rows.length, page: 1, page_size: 50, recorded: this.pagesRecorded } satisfies PageChangeList)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/page-changes\/[^/]+$/.test(path)) {
      const found = this.pageChanges.find((c) => path.endsWith(`/${c.id}`))
      return found ? json(found) : json({ detail: 'That change is no longer there.' }, 404)
    }
    if (/^\/sites\/[^/]+\/rereading$/.test(path)) {
      if (method === 'PUT') this.rereading = { ...this.rereading, on: (request.postDataJSON() as { on: boolean }).on }
      return json(this.rereading)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/search-updates$/.test(path)) return json(this.searchUpdates)
    if (method === 'GET' && /^\/sites\/[^/]+\/page-names$/.test(path)) {
      const q = (url.searchParams.get('q') ?? '').toLowerCase()
      return json(this.pageNames.filter((p) => `${p.title} ${p.address}`.toLowerCase().includes(q)))
    }
    if (/^\/sites\/[^/]+\/moves$/.test(path)) {
      if (method === 'GET') {
        const of = url.searchParams.get('page_id')
        const rows = this.moves.filter((m) => !of || (m.page.id === of && !m.apart))
        return json({ rows, total: rows.length, page: 1, page_size: 50 } satisfies MoveList)
      }
      const body = request.postDataJSON() as { moves: { old: string; new: string }[]; day?: string }
      this.movesAsked.push(body)
      const problems = body.moves.filter((m) => this.movesRefused[m.old]).map((m) => ({ ...m, why: this.movesRefused[m.old]! }))
      const joined = body.moves.filter((m) => !this.movesRefused[m.old])
      this.moves = [...joined.map((m, i): Move => ({ id: `n${this.moves.length + i}`, old: new URL(m.old, 'https://example.com').href, page: this.pageNames[0]!, how: 'person', day: body.day ?? null, by: 'Sam', apart: false })), ...this.moves]
      return json({ joined: joined.length, problems, outside: joined.filter((m) => m.old.startsWith('https://old.')).length } satisfies Joined)
    }
    const parted = /^\/sites\/[^/]+\/moves\/([^/]+)\/(apart|together)$/.exec(path)
    if (parted) {
      this.moves = this.moves.map((m) => (m.id === parted[1] ? { ...m, apart: parted[2] === 'apart' } : m))
      return json(this.moves.find((m) => m.id === parted[1]))
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/seo-tests$/.test(path)) {
      const size = 20
      const at = this.seoTests.findIndex((t) => t.id === url.searchParams.get('at'))
      const page = at < 0 ? Number(url.searchParams.get('page') ?? 1) : Math.floor(at / size) + 1
      return json({ rows: this.seoTests.slice((page - 1) * size, page * size), total: this.seoTests.length, page, page_size: size } satisfies SeoTestList)
    }
    if (method === 'POST' && /^\/sites\/[^/]+\/seo-tests$/.test(path)) {
      const body = request.postDataJSON() as { name: string; weeks: number; changed?: string; pages?: string[]; send?: string }
      this.testsStarted.push(body)
      const test: SeoTest = { id: `t${this.seoTests.length + 1}`, name: body.name, changed: body.changed ?? this.testOffer!.day, weeks: body.weeks, ready: '2027-01-05', over: false, pages: body.send ? [this.testOffer!.page] : this.pageNames.filter((p) => body.pages?.includes(p.id)), by: 'Sam', brief: null, revision: null, score: null, score_before: null }
      this.seoTests = [test, ...this.seoTests]
      return json(test, 201)
    }
    const tested = /^\/sites\/[^/]+\/seo-tests\/([^/]+)$/.exec(path)?.[1]
    if (tested && method === 'DELETE') {
      this.seoTests = this.seoTests.filter((t) => t.id !== tested)
      return route.fulfill({ status: 204 })
    }
    if (tested) return this.testResults[tested] ? json(this.testResults[tested]) : json({ detail: 'That test is no longer there. Someone may have deleted it.' }, 404)
    if (method === 'GET' && /^\/briefs\/[^/]+\/seo-test-offer$/.test(path)) return json(this.testOffer)
    const noted = /^\/sites\/[^/]+\/notes(?:\/([^/]+))?$/.exec(path)
    if (noted) {
      const rest = this.marks.filter((m) => m.id !== noted[1])
      if (method === 'DELETE') {
        this.marks = rest
        return route.fulfill({ status: 204 })
      }
      const body = request.postDataJSON() as { text: string; start: string; end: string; pages: string[] | null }
      const note: Mark = { kind: 'note', id: noted[1] ?? `n${this.marks.length + 1}`, start: body.start, end: body.end, title: body.text, whole_site: !body.pages, pages: this.pageNames.filter((p) => body.pages?.includes(p.id)), at: null, by: 'Sam', brief: null, revision: null, score: null }
      this.marks = [note, ...rest]
      return json(note, noted[1] ? 200 : 201)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/opportunities$/.test(path) && this.opportunities) {
      this.opportunitiesAsked.push(Object.fromEntries(url.searchParams))
      return json(this.opportunities)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/reports$/.test(path) && this.reports) return json(this.reports)
    if (method === 'GET' && /^\/sites\/[^/]+\/reports\/[^/]+\/card$/.test(path) && this.report) return json(this.report.card)
    if (method === 'GET' && /^\/sites\/[^/]+\/reports\/[^/]+\/chart$/.test(path)) return json(this.reportChart)
    if (method === 'GET' && /^\/sites\/[^/]+\/reports\/[^/]+$/.test(path) && this.report) {
      const asked = Object.fromEntries(url.searchParams)
      this.reportsAsked.push(asked)
      return json({ ...this.report, settings: { ...this.report.settings, ...JSON.parse(asked.settings ?? '{}') } } satisfies ReportAnswer)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/followed$/.test(path)) return json({ followed: this.followed.includes(url.searchParams.get('search')!) })
    if (method === 'GET' && /^\/sites\/[^/]+\/followed\/days$/.test(path)) return json(this.followedDays)
    if (method === 'PUT' && /^\/sites\/[^/]+\/followed$/.test(path)) {
      const sent = request.postDataJSON()
      this.followedSent.push(sent)
      this.followed = this.followed.filter((s) => !sent.searches.includes(s)).concat(sent.followed ? sent.searches : [])
      return route.fulfill({ status: 204 })
    }
    const savedReports = /^\/sites\/[^/]+\/saved-reports(?:\/([^/]+))?$/.exec(path)
    if (savedReports && this.reports) {
      const { saved } = this.reports
      const at = saved.findIndex((s) => s.id === savedReports[1])
      if (method === 'DELETE') {
        saved.splice(at, 1)
        return route.fulfill({ status: 204 })
      }
      const one: SavedReport = { ...saved[at], id: savedReports[1] ?? `saved-${saved.length + 1}`, ...request.postDataJSON() }
      if (at < 0) saved.push(one)
      else saved[at] = one
      return json(one, at < 0 ? 201 : 200)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/summary$/.test(path)) return json(this.summary)
    if (path === '/overview-layout') {
      if (method === 'PUT') this.overviewLayout = request.postDataJSON() as OverviewLayout
      return json(this.overviewLayout)
    }
    if (method === 'GET' && path === '/all-sites') {
      this.allSitesAsked.push(Object.fromEntries(url.searchParams))
      const group = url.searchParams.get('group')
      if (group && !this.allSites.groups.some((g) => g.id === group)) return json({ detail: 'That group is gone.' }, 404)
      const held = this.allSites.groups.find((g) => g.id === group)
      return json({ ...this.allSites, sites: this.allSites.sites.filter((s) => !held || held.sites.includes(s.id)), total: held ? this.allSites.total : null })
    }
    if (method === 'GET' && path === '/all-sites/across') {
      const asked = Object.fromEntries(url.searchParams)
      this.acrossAsked.push(asked)
      if (!this.across) return json({ detail: 'That took too long. Choose fewer days, or a group of fewer sites.' }, 400)
      const competing = asked.what === 'competing'
      const total = competing ? this.across.shared.length : this.across.moved.length
      return json({ ...this.across, moved: competing ? [] : this.across.moved, shared: competing ? this.across.shared : [], total })
    }
    if (method === 'GET' && path === '/all-sites/attention') {
      this.attentionAsked += 1
      return this.attention ? json(this.attention) : json({ detail: 'Server error' }, 500)
    }
    const moved = /^\/site-moves(?:\/([^/]+))?$/.exec(path)
    if (moved) {
      if (method === 'GET') return this.move ? json(moveSaid(this.move, url.searchParams)) : json({ detail: 'That move is gone, or one of its sites is.' }, 404)
      this.movesSent.push([method, method === 'DELETE' ? null : request.postDataJSON()])
      if (method === 'DELETE') return route.fulfill({ status: 204 })
      const { old, new: to, moved_on } = { ...this.move?.move, ...(request.postDataJSON() as Partial<SiteMove>) }
      const move = { id: 'm1', old: old!, new: to!, moved_on: moved_on! } satisfies SiteMove
      if (this.move) this.move.move = move
      return json(move, method === 'POST' ? 201 : 200)
    }
    const grouped = /^\/site-groups(?:\/([^/]+))?$/.exec(path)
    if (grouped && method !== 'GET') {
      const others = this.allSites.groups.filter((g) => g.id !== grouped[1])
      if (method === 'DELETE') {
        this.allSites.groups = others
        return route.fulfill({ status: 204 })
      }
      const group: GroupOfSites = { id: grouped[1] ?? `g${others.length + 1}`, can_change: true, mine: true, ...(request.postDataJSON() as Pick<GroupOfSites, 'name' | 'shared' | 'sites'>) }
      this.allSites.groups = [...others, group]
      return json(group, method === 'POST' ? 201 : 200)
    }
    const chosen = /^\/all-sites\/([^/]+)\/choice$/.exec(path)
    if (method === 'PUT' && chosen) {
      const choice = { site_id: chosen[1]!, ...(request.postDataJSON() as Omit<SiteChoice, 'site_id'>) }
      this.allSites.choices = [...this.allSites.choices.filter((c) => c.site_id !== choice.site_id), ...(choice.pinned || choice.hidden ? [choice] : [])]
      return json(this.allSites.choices)
    }
    if (method === 'GET' && /^\/sites\/[^/]+\/ideas$/.test(path) && this.ideas) {
      this.ideasAsked.push(Object.fromEntries(url.searchParams))
      return json(this.ideas)
    }
    if (method === 'POST' && /^\/sites\/[^/]+\/ideas\/cost$/.test(path)) return json({ to_build: 2, have_brief: 1, cost: 0.05 } satisfies OptimizeCost)
    if (method === 'POST' && /^\/sites\/[^/]+\/ideas\//.test(path)) {
      this.ideasSent.push([path.split('/').at(-1)!, request.postDataJSON()])
      return path.endsWith('dismiss') ? route.fulfill({ status: 204 }) : json({ built: 2 }, 202)
    }
    if (method === 'POST' && /^\/sites\/[^/]+\/opportunities\/dismiss$/.test(path)) {
      this.dismissed.push(request.postDataJSON())
      return route.fulfill({ status: 204 })
    }
    if (method === 'POST' && /^\/sites\/[^/]+\/optimise\/cost$/.test(path)) return json(this.optimizeCost)
    if (method === 'POST' && /^\/sites\/[^/]+\/optimise$/.test(path)) {
      this.optimized.push(request.postDataJSON())
      return json({ built: this.optimizeCost.to_build, given: 0 }, 202)
    }
    if (method === 'POST' && /^\/sites\/[^/]+\/scores/.test(path)) {
      const { pages = null, agreed } = request.postDataJSON() as { pages?: string[] | null; agreed?: number }
      if (path.endsWith('/stop')) {
        this.sitePages.scoring = { ...this.sitePages.scoring!, state: 'stopped' }
        return route.fulfill({ status: 204 })
      }
      const asked = this.sitePages.rows.filter((r) => (pages ? pages.includes(r.id) : r.score === null))
      const scored = asked.filter((r) => r.keyword)
      if (path.endsWith('/cost')) return json({ pages: scored.length, without_keyword: asked.length - scored.length, cost: scored.length * 0.03 })
      this.scoresAsked.push({ pages, agreed: agreed! })
      this.sitePages.scoring = { state: 'running', total: scored.length, done: 1, failed: 0, error: '' }
      return json(this.sitePages.scoring, 202)
    }
    if (method === 'PUT' && /^\/sites\/[^/]+\/pages\/[^/]+\/keyword$/.test(path)) {
      const { keyword } = request.postDataJSON() as { keyword: string }
      const row = this.sitePages.rows.find((r) => r.id === path.split('/')[4])!
      Object.assign(row, { keyword: keyword || 'gutter cleaning', keyword_source: keyword ? 'chosen' : 'suggested', keyword_position: this.sitePage.searches.find((s) => s.query === keyword.toLowerCase())?.position ?? null })
      return route.fulfill({ status: 204 })
    }
    if (method === 'GET' && path === '/sites') {
      return json({ can_manage: this.role === 'owner' || this.role === 'admin', sites: this.sites } satisfies Sites)
    }
    if (method === 'POST' && path === '/search-console/about') {
      const { site_url } = request.postDataJSON() as { site_url: string }
      return json(this.aboutProperties[site_url] ?? this.aboutProperty)
    }
    if (method === 'POST' && path === '/new-sites') {
      const sent = request.postDataJSON() as { sites: { name: string; home: string; country: string }[] }
      this.siteCreates.push(sent)
      const taken = sent.sites.find((n) => this.sites.some((s) => s.name === n.name))
      if (taken) return json({ detail: `There is already a site called ${taken.name}` }, 409)
      const made = sent.sites.map(({ name, home, country }): Site => {
        const url = new URL(home.includes('://') ? home : `https://${home}`)
        return {
          name, home: url.href, scopes: [{ host: url.hostname, path: url.pathname, kind: 'include' }], markets: [{ country, language: 'en', is_primary: true }],
          sitemaps: [], pages: [], respect_robots: true, rate: 2, include: [], exclude: [],
          id: '', is_default: false, briefs: 0, created: WHEN,
          page_count: 0, read_cost_max: 0, find_status: 'idle', find_error: '', find_problems: [], found_at: null,
          index_status: 'idle', index_error: '', index_total: 0, index_read: 0, index_failed: 0, index_excluded: 0, index_refused: 0, index_cost: 0, indexed_at: null, title_suffix: '', title_suffix_set: false, limits: { losing_percent: 20, losing_share: 5, losing_least: 5, losing_most: 10, close_from: 4, close_to: 20, close_impressions: 100 },
        }
      })
      for (const site of made) {
        Object.assign(site, { id: `s${this.sites.length + 1}`, is_default: this.sites.length === 0 })
        this.sites.push(site)
      }
      return json(made, 201)
    }
    if (method === 'POST' && path.endsWith('/find-pages')) {
      const site = this.sites.find((s) => path === `/sites/${s.id}/find-pages`)
      if (!site) return json({ detail: 'That site no longer exists.' }, 404)
      // Found at once here; the server queues a run and the screen checks back.
      Object.assign(site, { find_status: 'done', page_count: this.pagesFound, read_cost_max: this.pagesFound * 0.005, found_at: WHEN })
      return json(site, 202)
    }
    if (method === 'POST' && /^\/sites\/[^/]+\/read-pages/.test(path)) {
      this.siteReads.push(path + (url.search ?? ''))
      if (this.readRefused) {
        await new Promise((r) => setTimeout(r, 800))
        return json({ detail: this.readRefused }, 409)
      }
      const site = this.sites.find((s) => path === `/sites/${s.id}/read-pages`)
      if (!site) return json({ detail: 'That site no longer exists.' }, 404)
      if (this.readOverBudget && !url.searchParams.has('over_budget')) {
        return json({
          detail: 'This could take the workspace over its monthly budget. Go ahead anyway?',
          budget: { month: '2026-12', budget: 1, spent: 0.5, left: 0.5, estimate: site.read_cost_max, can_go_ahead: true },
        }, 409)
      }
      Object.assign(site, { index_status: 'finding', index_total: site.page_count, ...this.readingAs })
      return json(site, 202)
    }
    if (method === 'PUT' && path.startsWith('/sites/')) {
      const sent = request.postDataJSON() as Site
      this.siteEdits.push(sent as unknown as Record<string, unknown>)
      const site = this.sites.find((s) => `/sites/${s.id}` === path)
      if (!site) return json({ detail: 'That site no longer exists.' }, 404)
      // As the server does: true moves the default here, false changes nothing.
      if (sent.is_default) this.sites.forEach((s) => { s.is_default = s === site })
      Object.assign(site, { name: sent.name, home: sent.home, sitemaps: sent.sitemaps, limits: sent.limits })
      return json(site)
    }
    if (method === 'DELETE' && path.startsWith('/sites/')) {
      ;(this.searchConsole[path.slice('/sites/'.length)] ?? []).filter((r) => r.history && r.shared === 0).forEach((r) => this.keep(r))
      this.sites = this.sites.filter((s) => `/sites/${s.id}` !== path)
      return route.fulfill({ status: 204 })
    }
    if (method === 'GET' && path === '/automation/') {
      return json({ can_manage: this.role === 'owner' || this.role === 'admin', base_url: 'http://localhost:5173', ...this.automation } satisfies Automation)
    }
    if (method === 'GET' && path === '/publishing') {
      return json({ connections: this.connections, problem: url.searchParams.has('problem') ? "Nothing was connected: OpenOptimize wasn't approved in WordPress." : null } satisfies PublishConnections)
    }
    if (method === 'GET' && path === `/publishing/briefs/${BRIEF_ID}`) {
      const next = this.publications.some((p) => p.sending) ? this.sends.shift() : undefined
      if (next) this.publications = this.publications.map((p) => (p.sending ? { ...p, ...next } : p))
      if (this.role === 'guest') return json({ detail: 'Your role does not allow that.' }, 403)
      if (this.role === 'viewer') return json({ can_send: false, chosen: null, connections: [], publications: [], seen: this.seen } satisfies SendingInfo)
      const connections = this.connections.map(({ id, name, address, stopped }) => ({ id, name, address, stopped, post_types: POST_TYPES, can_add_categories: false, can_go_live: true, time_zone: 'Pacific/Auckland', seo: 'yes' as const, description_as_excerpt: false, ...this.choice }))
      return json({ can_send: true, chosen: this.publications.at(-1)?.connection ?? connections[0]?.id ?? null, connections, publications: this.publications, seen: [] } satisfies SendingInfo)
    }
    if (method === 'GET' && path === `/publishing/briefs/${BRIEF_ID}/history`) return json({ attempts: this.attempts })
    if (method === 'GET' && path.startsWith(`/publishing/briefs/${BRIEF_ID}/history/`)) {
      return json({ title: 'How to clean gutters', slug: 'how-to-clean-gutters', status: 'draft', excerpt: '', seo_title: 'Clean gutters', description: '', social_title: 'Gutters, the safe way', social_description: '', social_image: true, categories: ['Gutters'], tags: [], featured: true, images: 2, content: '<!-- wp:paragraph -->\n<p>Words.</p>\n<!-- /wp:paragraph -->' } satisfies SentPost)
    }
    if (method === 'GET' && /^\/publishing\/briefs\/[^/]+\/connections\/[^/]+\/address$/.test(path)) {
      if (this.unchecked === 'fails') return json({ detail: 'The site did not answer.' }, 502)
      const first = !this.publications.some((p) => p.post)
      return json({ address: this.address && `${this.address}${url.searchParams.get('slug') || 'the-keyword'}/`, found: first ? this.found : null, missing: first ? this.cameFrom : '', unchecked: first && this.unchecked, seen: this.unread } satisfies SendAhead)
    }
    if (method === 'GET' && /^\/publishing\/connections\/[^/]+\/posts$/.test(path)) {
      const words = (url.searchParams.get('search') ?? '').toLowerCase()
      return json({ posts: this.sitePosts.filter((p) => p.title.toLowerCase().includes(words) || p.link === words) })
    }
    if (method === 'GET' && /^\/publishing\/connections\/[^/]+\/terms$/.test(path)) {
      const words = (url.searchParams.get('search') ?? '').toLowerCase()
      return json({ terms: this.terms[url.searchParams.get('kind') as 'categories' | 'tags'].filter((t) => t.name.toLowerCase().includes(words)) })
    }
    if (path.startsWith('/publishing/')) {
      const body = method === 'DELETE' ? null : request.postDataJSON() as Record<string, unknown>
      this.publishing.push({ method, path, body })
      if (path === `/publishing/briefs/${BRIEF_ID}/send`) {
        const row: Publication = { ...publication(String(body?.connection)), ...this.publications.find((p) => p.connection === body?.connection), sending: true, progress: 'Waiting to start', error: '', left_out: {} }
        this.publications = [...this.publications.filter((p) => p.connection !== row.connection), row]
        return json(row, 202)
      }
      const linking = new RegExp(`^/publishing/briefs/${BRIEF_ID}/connections/([^/]+)/link$`).exec(path)?.[1]
      if (linking) {
        const was = this.publications.find((p) => p.connection === linking) ?? publication(linking)
        const there = [...this.sitePosts, ...(this.found ? [this.found] : [])].find((p) => p.id === body?.id)
        const row: Publication = !there ? { ...was, post: null } : {
          ...was, settings: { ...was.settings, post_type: there.type },
          post: { link: there.link, edit_link: `https://example.com/wp-admin/post.php?post=${there.id}&action=edit`, status: there.status, date: null, slug: there.link.split('/').at(-2) ?? '', asked_slug: '', linked: true, can_unlink: true },
        }
        this.publications = [...this.publications.filter((p) => p.connection !== linking), row]
        return json(row)
      }
      if (path === `/publishing/briefs/${BRIEF_ID}/settings`) {
        const { connection: id, ...changes } = body as { connection: string }
        const was = this.publications.find((p) => p.connection === id) ?? publication(id)
        const row = { ...was, settings: { ...was.settings, ...changes } }
        this.publications = [...this.publications.filter((p) => p.connection !== id), row]
        return json(row)
      }
      if (/^\/publishing\/connections\/[^/]+\/terms$/.test(path)) return json({ id: 99, name: String(body?.name) }, 201)
      if (path === '/publishing/start') {
        if (body?.address === 'http://old.example.com') return json({ detail: "This site doesn't use https." }, 400)
        return json({ state: 'a-state', address: 'https://example.com', site_title: 'Northern Rivers Plumbing', authorise_url: this.approves ? `${url.origin}/settings/integrations?connected=1` : null, approval_needs_https: this.approvalNeedsHttps, profile_url: 'https://example.com/wp-admin/profile.php' } satisfies FoundWordPress)
      }
      if (path === '/publishing/finish') {
        this.connections.push(connection())
        return json(connection(), 201)
      }
      const row = this.connections.find((c) => path === `/publishing/connections/${c.id}`)
      if (!row) return json({ detail: 'That connection no longer exists.' }, 404)
      if (method === 'PATCH') return json(Object.assign(row, body))
      this.connections = this.connections.filter((c) => c !== row)
      return route.fulfill({ status: 204 })
    }
    if (method === 'GET' && path === '/settings') {
      // As the server: settings need see_all, which a guest lacks.
      if (this.role === 'guest') return json({ detail: 'You do not have access to this.' }, 403)
      return json({ can_manage: this.role === 'owner' || this.role === 'admin', score_split: this.split, default_score_split: split, ai_score_split: this.aiSplit, default_ai_score_split: AI_SPLIT } satisfies WorkspaceSettings)
    }

    this.unhandled.push(`${method} ${path}${url.search}`)
    return json({ detail: 'Not answered by the test API.' }, 404)
  }
}

/** Those asked for, as the server narrows them. */
const moveSaid = (move: MoveReport, asked: URLSearchParams): MoveReport => {
  const pages = asked.get('show') === 'all' ? move.pages : move.pages.filter((p) => p.state !== 'across' && p.state !== 'waiting')
  return { ...move, pages, total: pages.length }
}
