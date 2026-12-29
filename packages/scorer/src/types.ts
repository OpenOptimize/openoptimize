// The contract between the brief builder (Python), the scorer and the app.
// Change it only together with SCHEMA_VERSION and docs/methodology.

export const SCHEMA_VERSION = 1

export type Tier = 'essential' | 'important' | 'nice' | 'longtail'

export type Term = {
  id: string
  /** Display form, as most competitors write it. */
  term: string
  /** Every surface form that counts as this term, including the display form. */
  variants: string[]
  tier: Tier
  /** Importance, 0.5 to 3.0. */
  weight: number
  /** Target range of uses, for a draft of typical competitor length. */
  min: number
  max: number
  /** Uses per competitor, in the order of `Brief.competitors`. Evidence only. */
  uses: number[]
  /** How many competitors use it at all, and how many in a heading. Evidence only. */
  usedBy: number
  inHeadings: number
  /** Facts about the term, each 0 to 1. Before builder 0.15.0 they made up the weight. Evidence only. */
  signals: { prevalence: number; headings: number; specificity: number; relevance: number }
  /**
   * What the weight is made of since builder 0.15.0: the term's share of a page's words, how rare
   * it is in everyday English, and the two multiplied as a share of the brief's highest. Evidence only.
   */
  tfidf?: { tf: number; idf: number; share: number }
  /** Set when the person asked for this term ("also cover"). Evidence only. */
  added?: boolean
}

/** How much a check counts within the structure part. Absent means 1. */
type CheckWeight = { weight?: number }

/**
 * A range someone set in place of the ranking pages' own, which is kept here: null when the pages
 * gave none, and without `max` where an older brief asked for a least number only. Evidence only:
 * the check is scored on its `min` and `max` whoever set them. Absent when nobody did.
 */
type OwnRange = { original?: { min: number; max?: number } | null }

export type Check = CheckWeight &
  (
    | { id: string; kind: 'keyword_in_title' }
    | { id: string; kind: 'keyword_in_intro' }
    | { id: string; kind: 'min_subheadings'; min: number }
    | { id: string; kind: 'terms_in_subheadings'; min: number }
    /** Counts of blocks, each with the range the ranking pages fall in. */
    | { id: string; kind: 'subheading_range'; min: number; max: number } & OwnRange
    | { id: string; kind: 'paragraph_range'; min: number; max: number } & OwnRange
    | { id: string; kind: 'image_range'; min: number; max: number } & OwnRange
    /** The SEO title and meta description, written beside the draft. Lengths are in characters. */
    | { id: string; kind: 'keyword_in_seo_title' }
    | { id: string; kind: 'seo_title_length'; min: number; max: number; general?: boolean }
    | { id: string; kind: 'keyword_in_description' }
    | { id: string; kind: 'description_length'; min: number; max: number; general?: boolean }
  )

export type Competitor = {
  rank: number
  url: string
  domain: string
  title: string
  /** The description the search results showed for the page. Evidence only. Absent on older briefs and where there was no search. */
  description?: string
  words: number
  subheadings: number
  /** Evidence only. Absent on briefs built before these were counted. */
  paragraphs?: number
  images?: number
  /** The page's subheadings in order, for the outline view. Evidence only: never scored. Absent on older briefs and on pages that were not read. */
  headings?: { level: 2 | 3; text: string }[]
  /** Why the page was left out of the brief, if it was. */
  excluded: string | null
  /** Its address was added by a person, not found by a search, so its rank is 0. Evidence only. */
  added?: boolean
  /** Its own score against this brief, from this scorer. */
  score: number | null
  /** Which keyword's search found the page, when the brief has more than one. Evidence only. */
  keyword?: string
  /** The page's readable text is under a tenth of what it shows, so its counts may miss much of it. Evidence only. */
  thin?: boolean
  /** How long the page's sentences run: average words, and the share over the long-sentence mark as a whole percent. Evidence only. Absent on older briefs and on pages that were not read. */
  reading?: { sentences: number; average: number; long: number; /** From builder 0.20.0, on English pages. */ grade?: number }
}

/** A from-to range the ranking pages fall in. */
export type Span = { min: number; max: number }

/**
 * How long the ranking pages' sentences run: the middle half of the pages for
 * average words a sentence, and for the share of long sentences as a whole
 * percent. A guide only, never scored.
 */
export type ReadingGuide = { average: Span; long: Span; /** Flesch-Kincaid grade. From builder 0.20.0, on English briefs. */ grade?: Span }

export type Weights = { coverage: number; usage: number; structure: number }

export type Brief = {
  schema: number
  builder: string
  keyword: string
  /** Content words of the keyword. All must appear for a keyword check to pass. */
  keywordTokens: string[]
  locale: { country: string; language: string; device: string }
  fetchedAt: string
  weights: Weights
  terms: Term[]
  checks: Check[]
  /** Guide only. Carries no weight. `goal` is a word goal someone set, beside the ranking pages' own figures. */
  words: { min: number; max: number; median: number; goal?: number }
  competitors: Competitor[]
  questions: string[]
  /** The "also cover" keywords the brief was built with. Evidence only. */
  also?: string[]
  /** Terms the person left out, each with its place in the full list. Never scored. */
  off?: (Term & { at: number })[]
  /**
   * Words on at least three of the pages that the builder did not make terms, most useful first, with
   * the pages using each and why. Evidence only. Absent on briefs built before builder 0.21.0.
   */
  dropped?: { term: string; pages: number; out: string }[]
  /** Guide only. Carries no weight. Absent on briefs built before builder 0.9.0, and when too few pages had sentences to read. */
  reading?: ReadingGuide
}

/**
 * The page's SEO title and meta description. They are not part of the draft's
 * text: no term is counted in them, and only their own checks read them.
 */
export type PageMeta = { title: string; description: string }

/**
 * A length to aim for, in characters. `general` when it is the general guide
 * rather than a range taken from the search results (too few had one).
 */
export type Guide = { min: number; max: number; general?: boolean }

/** An image is a block with no text: it is counted, never read. */
export type BlockType = 'h1' | 'h2' | 'h3' | 'p' | 'li' | 'quote' | 'other' | 'image'
export type Block = { type: BlockType; text: string }

/**
 * Sentences in a document's paragraphs: how many, their
 * words, how many are long, the average words a sentence and the share that
 * are long (0 to 1). Both are 0 when there are no sentences.
 */
export type Reading = { sentences: number; words: number; long: number; average: number; longShare: number; /** Flesch-Kincaid grade. It means something for English only. */ grade?: number }

/** The block counts the structure checks look at. */
export type Shape = { subheadings: number; paragraphs: number; images: number }

export type Status = 'missing' | 'low' | 'ok' | 'over'

export type TermResult = {
  id: string
  count: number
  status: Status
  /** Share of this term's coverage earned, 0 to 1. */
  credit: number
  /** Share of this term's usage earned: 1 in range, 0.5 below or above, 0 missing. */
  inRange: number
  /** Score points still available from this term. */
  gain: number
}

export type CheckResult = { id: string; label: string; fix: string; pass: boolean; gain: number }

export type Action = { id: string; text: string; detail: string; gain: number; termId?: string }

export type Result = {
  scorer: string
  score: number
  coverage: number
  usage: number
  structure: number
  weights: Weights
  terms: TermResult[]
  checks: CheckResult[]
  actions: Action[]
  words: number
  subheadings: number
  paragraphs: number
  images: number
  /** How the draft's sentences run. A guide only: it never moves the score. */
  reading: Reading
}
