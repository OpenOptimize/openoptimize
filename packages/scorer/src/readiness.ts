// The tips shown under the AI search score: plain rules with no points, never part of either score.
// See docs/decisions/0084-ai-score-screen.md for which tips and why; 0039 is where they started.
import { chars, guides, SCORER_VERSION } from './score.ts'
import { countWords } from './tokenize.ts'
import type { Block, Brief, PageMeta } from './types.ts'
import { blocksFromDoc, type PMNode } from './tiptap.ts'

export type ReadinessCheckId = 'lists_or_tables' | 'long_paragraphs' | 'vague_claims' | 'question_headings' | 'heading_order' | 'title_and_description'

export type ReadinessCheck = {
  id: ReadinessCheckId
  /** The goal, as a sentence that is true once it is met: "Paragraphs are 120 words or fewer". */
  name: string
  /** What the check asks for and why, in a sentence or two. The same for every draft. */
  about: string
  /** What this draft has. */
  found: string
  /** What to do to pass. Empty when the check passes. */
  fix: string
  pass: boolean
}

export type Readiness = {
  scorer: string
  checks: ReadinessCheck[]
}

/** Words in a paragraph before it is worth splitting. A house number: no source gives one (docs/decisions/0084). */
export const LONG_PARAGRAPH = 120

/** The share of subheadings to phrase as questions. Always at least one. */
export const QUESTION_SHARE = 0.25

// Claims with nothing behind them. A short list on purpose: each is vague wherever it is used. English drafts only.
const VAGUE = /\b(?:cutting[- ]edge|state[- ]of[- ]the[- ]art|world[- ]class|best[- ]in[- ]class|industry[- ]leading|game[- ]chang(?:er|ing)|next[- ]generation|(?:studies|research) (?:shows?|suggests?|says?)|(?:many )?experts (?:say|agree|believe|recommend))\b/giu

// A subheading that starts with one of these is phrased as a question, with or
// without a question mark. English drafts only; a question mark counts in any language.
const ASKING = new Set(['how', 'what', 'why', 'when', 'where', 'which', 'who', 'whom', 'whose', 'can', 'could', 'do', 'does', 'did', 'is', 'are', 'was', 'were', 'should', 'would', 'will', 'may', 'must', 'has', 'have'])

const plural = (n: number, one: string, many = one + 's') => (n === 1 ? one : many)
// The first word, past any opening quotation mark, bracket or other punctuation.
const firstWord = (text: string) => (text.toLowerCase().replace(/^[^\p{L}\p{N}]+/u, '').match(/^\p{L}+/u) ?? [''])[0]
const isHeading = (b: Block) => b.type === 'h1' || b.type === 'h2' || b.type === 'h3'
const isText = (b: Block) => b.type !== 'image' && !isHeading(b)
const quoted = (text: string) => {
  const t = text.trim()
  return `"${t.length > 40 ? t.slice(0, 39).trimEnd() + '…' : t}"`
}

/** Whether a subheading is phrased as a question. */
export function isQuestion(text: string, english = true): boolean {
  const t = text.trim()
  // Latin, full-width and Arabic question marks, at the end once closing quotes, brackets and the space some languages put before them are set aside (German closes with “, which Unicode files as an opening quote; the straight and full-width quotes " ' ＂ ＇ and the ornament quotes ❛ ❜ ❝ ❞ ❮ ❯ belong to no quote category), and the Spanish opening mark.
  if (/[?？؟][\s\p{Pe}\p{Pf}\p{Pi}"'＂＇❛❜❝❞❮❯]*$/u.test(t) || t.startsWith('¿')) return true
  return english && ASKING.has(firstWord(t))
}

/** How many tables a document has. Blocks cannot tell a table cell from other text, so the document is asked. */
export function tablesInDoc(doc: PMNode): number {
  let n = doc.type === 'table' ? 1 : 0
  for (const c of doc.content ?? []) n += tablesInDoc(c)
  return n
}

const hasText = (n: PMNode): boolean => (n.text ?? '').trim() !== '' || (n.content ?? []).some(hasText)

/** How many list items in a document have text. Blocks can lose a list: an item holding only a quote reads as a quote. */
export function listsInDoc(doc: PMNode): number {
  let n = (doc.type === 'listItem' || doc.type === 'taskItem') && hasText(doc) ? 1 : 0
  for (const c of doc.content ?? []) n += listsInDoc(c)
  return n
}

function longParagraphs(blocks: Block[]): ReadinessCheck {
  const long = blocks.filter((b) => b.type === 'p' && countWords(b.text) > LONG_PARAGRAPH)
  const most = Math.max(0, ...long.map((b) => countWords(b.text)))
  return {
    id: 'long_paragraphs',
    name: `Paragraphs are ${LONG_PARAGRAPH} words or fewer`,
    about: `Microsoft advises against walls of text, which blur separate ideas together.`,
    found: long.length ? `${long.length} ${plural(long.length, 'paragraph is', 'paragraphs are')} over ${LONG_PARAGRAPH} words; the longest has ${most}.` : `No paragraph is over ${LONG_PARAGRAPH} words.`,
    fix: long.length ? `Split the paragraph that starts ${quoted(long[0]!.text)}` : '',
    pass: !long.length,
  }
}

// The editor's H4 to H6 read as H3 (blocksFromDoc), so a jump from H3 to H5 is not seen.
function headingOrder(blocks: Block[]): ReadinessCheck {
  const heads = blocks.filter(isHeading)
  const base = { id: 'heading_order' as const, name: 'The headings are in order', about: 'One title (H1) at the top, then H2s, with H3s inside them. The order tells a reader, and a search engine, which part belongs to which.' }
  const wrong = (found: string, fix: string): ReadinessCheck => ({ ...base, found, fix, pass: false })
  const titles = heads.filter((b) => b.type === 'h1')
  if (titles.length > 1) return wrong(`The draft has ${titles.length} titles (H1).`, `Make ${quoted(titles[1]!.text)} an H2`)
  if (titles.length && heads[0]!.type !== 'h1') return wrong(`The subheading ${quoted(heads[0]!.text)} comes before the title.`, 'Move the title to the top')
  if (!titles.length && blocks.length) return wrong('The draft has no title (H1).', 'Add a title at the top, as a Heading 1')
  const subs = heads.filter((b) => b.type !== 'h1')
  if (subs[0]?.type === 'h3') return wrong(`The first subheading, ${quoted(subs[0].text)}, is an H3.`, 'Make it an H2')
  return { ...base, found: subs.length ? 'The headings are in order.' : 'There are no subheadings to put in order.', fix: '', pass: true }
}

function vagueClaims(blocks: Block[]): ReadinessCheck {
  const found = blocks.flatMap((b) => (isText(b) ? [...b.text.matchAll(VAGUE)].map((m) => m[0]) : []))
  return {
    id: 'vague_claims',
    name: 'There are no vague claims',
    about: 'Words such as "cutting-edge" or "studies show" say nothing a reader can check. Microsoft recommends facts instead. English only.',
    found: found.length ? `The draft says ${quoted(found[0]!)}${found.length > 1 ? ` and ${found.length - 1} more like it` : ''}.` : 'None found.',
    fix: found.length ? 'Say what it does, by how much, or who found it' : '',
    pass: !found.length,
  }
}

// Every subheading: H2 and H3 blocks, which include the editor's H4 to H6 (blocksFromDoc reads them as H3, as the structure checks do).
function questionHeadings(blocks: Block[], english: boolean): ReadinessCheck {
  const subs = blocks.filter((b) => b.type === 'h2' || b.type === 'h3')
  const need = Math.max(1, Math.ceil(subs.length * QUESTION_SHARE))
  const asked = subs.filter((b) => isQuestion(b.text, english)).length
  const short = need - asked
  return {
    id: 'question_headings',
    name: 'A quarter of the subheadings are questions',
    about: 'Phrased the way people ask, and at least one. A heading that matches a question points straight to its answer.',
    found: subs.length === 0 ? 'The draft has no subheadings yet.' : `${asked} of ${subs.length} ${plural(subs.length, 'subheading')} ${asked === 1 ? 'is a question' : 'are questions'} (aim for ${need}).`,
    fix: short > 0 ? (subs.length === 0 ? 'Add a subheading phrased as a question' : `Phrase ${short} more ${plural(short, 'subheading')} as ${plural(short, 'a question', 'questions')}`) : '',
    pass: short <= 0,
  }
}

function listsOrTables(blocks: Block[], tables: number, lists: number): ReadinessCheck {
  // Lists are only said to be there: a list item with two paragraphs reads as two blocks, so a count would mislead.
  const list = lists > 0 || blocks.some((b) => b.type === 'li')
  const pass = list || tables > 0
  const has = [list ? 'a list' : '', tables ? `${tables} ${plural(tables, 'table')}` : ''].filter(Boolean).join(' and ')
  return {
    id: 'lists_or_tables',
    name: 'There is a list or table',
    about: 'Steps, options and comparisons laid out this way are easy to lift whole.',
    found: pass ? `The draft has ${has}.` : 'The draft has no list or table.',
    fix: pass ? '' : 'Turn steps, options or a comparison into a list or table',
    pass,
  }
}

function titleAndDescription(brief: Pick<Brief, 'checks'>, meta: PageMeta): ReadinessCheck {
  const g = guides(brief)
  const fields = [
    { name: 'SEO title', a: 'an', have: chars(meta.title), ...g.title },
    { name: 'meta description', a: 'a', have: chars(meta.description), ...g.description },
  ]
  const range = (f: { min: number; max: number }) => (f.min === f.max ? `${f.min}` : `${f.min} to ${f.max}`)
  const fixes = fields.flatMap((f) =>
    f.have === 0
      ? [`write ${f.a} ${f.name} of ${range(f)} characters`]
      : f.have < f.min
        ? [`lengthen the ${f.name} by ${f.min - f.have} ${plural(f.min - f.have, 'character')}`]
        : f.have > f.max
          ? [`shorten the ${f.name} by ${f.have - f.max} ${plural(f.have - f.max, 'character')}`]
          : [],
  )
  const fix = fixes.join(' and ')
  return {
    id: 'title_and_description',
    name: 'The SEO title and meta description are the right length',
    about: `${range(g.title)} characters for the title and ${range(g.description)} for the description. Answer engines read both to decide what a page is about.`,
    found: `The SEO title has ${fields[0]!.have} ${plural(fields[0]!.have, 'character')} and the meta description ${fields[1]!.have}.`,
    fix: fix ? fix.charAt(0).toUpperCase() + fix.slice(1) : '',
    pass: !fix,
  }
}

/** The tips for an editor document: the same reading the editor, the Scoring screen and the server use, so they cannot drift apart. */
export function readinessFromDoc(brief: Pick<Brief, 'checks'> & { locale?: Brief['locale'] }, doc: PMNode, meta: PageMeta = { title: '', description: '' }): Readiness {
  return readiness(brief, blocksFromDoc(doc), meta, tablesInDoc(doc), listsInDoc(doc))
}

/**
 * The tips for a draft. Advice only: it
 * gives no number, nothing here changes `score()`, and nothing from `score()` is
 * read here. `tables` and `lists` are how many tables and non-empty list items
 * the draft has (see `tablesInDoc` and `listsInDoc`): the blocks alone cannot
 * always tell.
 */
export function readiness(brief: Pick<Brief, 'checks'> & { locale?: Brief['locale'] }, given: Block[], meta: PageMeta = { title: '', description: '' }, tables = 0, lists = 0): Readiness {
  // A blank block is no block, as blocksFromDoc already treats it, so blocks passed in directly read the same as a document.
  const blocks = given.filter((b) => b.type === 'image' || b.text.trim() !== '')
  const english = !brief.locale || brief.locale.language.toLowerCase().startsWith('en')
  const checks = [listsOrTables(blocks, tables, lists), longParagraphs(blocks), ...(english ? [vagueClaims(blocks)] : []), questionHeadings(blocks, english), headingOrder(blocks), titleAndDescription(brief, meta)]
  return { scorer: SCORER_VERSION, checks }
}
