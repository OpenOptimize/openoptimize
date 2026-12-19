// AI search advice: plain rules about how easy a draft is to lift an answer
// from. Advice only: no number, and never part of the content score. See
// docs/decisions/0039-ai-search-readiness.md for each rule and why there is no number.
import { chars, guides, SCORER_VERSION } from './score.ts'
import { countWords } from './tokenize.ts'
import type { Block, Brief, PageMeta } from './types.ts'
import { blocksFromDoc, type PMNode } from './tiptap.ts'

export type ReadinessCheckId = 'answer_first' | 'sections' | 'question_headings' | 'lists_or_tables' | 'title_and_description'

export type ReadinessCheck = {
  id: ReadinessCheckId
  /** Short name, such as "Answers first". */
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

/** How long the opening answer may be, in words as the scorer counts them. */
export const ANSWER_WORDS = { min: 10, max: 60 } as const

/** How many H2 sections a draft needs, each with text under it. */
export const MIN_SECTIONS = 2

/** The share of subheadings to phrase as questions. Always at least one. */
export const QUESTION_SHARE = 0.25

// An opening that starts with one of these leans on text the reader has not
// seen, so it cannot be quoted on its own. English drafts only.
const LEANING = new Set(['this', 'that', 'these', 'those', 'it', 'its', 'they', 'their', 'them', 'here', 'above', 'below', 'but', 'and', 'so', 'also', 'however'])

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

function answerFirst(blocks: Block[], english: boolean): ReadinessCheck {
  const base = {
    id: 'answer_first' as const,
    name: 'Answers first',
    about: `The opening paragraph answers the question on its own, in ${ANSWER_WORDS.min} to ${ANSWER_WORDS.max} words, before the first subheading. AI answers often quote a page's first clear answer.`,
  }
  // The opening is the first block after the first H1 (from the top when there is none), skipping only images:
  // text above the title is not an opening, and a heading straight after it, a second H1 included, means there is none.
  // (Blank blocks were dropped before this runs.)
  const h1 = blocks.findIndex((b) => b.type === 'h1')
  const at = blocks.findIndex((b, i) => i > h1 && b.type !== 'image')
  const first = at < 0 ? undefined : blocks[at]
  if (!first) return { ...base, found: 'There is no opening paragraph yet.', fix: `Open with a ${ANSWER_WORDS.min} to ${ANSWER_WORDS.max} word answer to the question`, pass: false }
  // Checked first: whatever follows the title, a subheading above it has to move before any opening can pass.
  if (h1 > 0 && blocks.slice(0, h1).some((b) => b.type === 'h2' || b.type === 'h3')) return { ...base, found: 'A subheading comes before the title.', fix: 'Move the subheading below the title, and put a short answer straight after the title', pass: false }
  if (first.type === 'h1') return { ...base, found: 'A second H1 comes straight after the title.', fix: 'Put a short answer straight after the title', pass: false }
  if (isHeading(first)) return { ...base, found: 'The draft opens with a subheading.', fix: 'Put a short answer above your first subheading', pass: false }
  // Only images lie between the H1 and the opening, so a subheading before the opening sits above the title.
  if (blocks.slice(0, at).some((b) => b.type === 'h2' || b.type === 'h3')) return { ...base, found: 'A subheading comes before the title.', fix: 'Move the subheading below the title, and put a short answer straight after the title', pass: false }
  if (first.type !== 'p') return { ...base, found: `The draft opens with a ${first.type === 'li' ? 'list' : first.type === 'quote' ? 'quote' : 'table or code'}, not a paragraph.`, fix: 'Open with a short paragraph that answers the question', pass: false }
  const words = countWords(first.text)
  const lead = firstWord(first.text)
  if (words < ANSWER_WORDS.min) return { ...base, found: `The opening paragraph has ${words} ${plural(words, 'word')}.`, fix: `Grow the opening into a full answer of at least ${ANSWER_WORDS.min} words`, pass: false }
  if (words > ANSWER_WORDS.max) return { ...base, found: `The opening paragraph has ${words} words.`, fix: `Cut the opening to ${ANSWER_WORDS.max} words or fewer, or split it after the answer`, pass: false }
  if (english && LEANING.has(lead)) return { ...base, found: `The opening paragraph starts with "${lead}", which leans on text the reader has not seen.`, fix: 'Start the opening with the subject itself, so it reads on its own', pass: false }
  return { ...base, found: `The opening paragraph has ${words} words and comes before the first subheading.`, fix: '', pass: true }
}

function sections(blocks: Block[]): ReadinessCheck {
  const base = {
    id: 'sections' as const,
    name: 'Sections',
    about: `At least ${MIN_SECTIONS} H2 sections, each with text under it. Clear sections let an answer engine lift one part of the page without the rest.`,
  }
  // A section runs from its H2 to the next H2 or H1. Text under an H3 inside it counts.
  const found: { title: string; text: boolean }[] = []
  let current: { title: string; text: boolean } | null = null
  for (const b of blocks) {
    if (b.type === 'h2') found.push((current = { title: b.text, text: false }))
    else if (b.type === 'h1') current = null
    else if (current && isText(b)) current.text = true
  }
  const empty = found.filter((s) => !s.text)
  const short = MIN_SECTIONS - found.length
  const has = `The draft has ${found.length} H2 ${plural(found.length, 'section')}${empty.length ? `, ${empty.length} with nothing under ${empty.length === 1 ? 'it' : 'them'}` : ''}.`
  if (empty.length) return { ...base, found: has, fix: `Write something under ${empty.slice(0, 2).map((s) => quoted(s.title)).join(' and ')}${empty.length > 2 ? ` and ${empty.length - 2} more` : ''}`, pass: false }
  if (short > 0) return { ...base, found: has, fix: `Add ${short} more H2 ${plural(short, 'section')}, each with text under it`, pass: false }
  return { ...base, found: `The draft has ${found.length} H2 sections, each with text under it.`, fix: '', pass: true }
}

// Every subheading: H2 and H3 blocks, which include the editor's H4 to H6 (blocksFromDoc reads them as H3, as the structure checks do).
function questionHeadings(blocks: Block[], english: boolean): ReadinessCheck {
  const subs = blocks.filter((b) => b.type === 'h2' || b.type === 'h3')
  const need = Math.max(1, Math.ceil(subs.length * QUESTION_SHARE))
  const asked = subs.filter((b) => isQuestion(b.text, english)).length
  const short = need - asked
  return {
    id: 'question_headings',
    name: 'Question headings',
    about: 'Some subheadings are phrased the way people ask: a quarter of them, and at least one. A heading that matches a question points straight to its answer.',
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
    name: 'Lists or tables',
    about: 'At least one list or table. Steps, options and comparisons laid out this way are easy to lift whole.',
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
    name: 'Title and description',
    about: `The SEO title is ${range(g.title)} characters and the meta description ${range(g.description)}. Answer engines read both to decide what a page is about.`,
    found: `The SEO title has ${fields[0]!.have} ${plural(fields[0]!.have, 'character')} and the meta description ${fields[1]!.have}.`,
    fix: fix ? fix.charAt(0).toUpperCase() + fix.slice(1) : '',
    pass: !fix,
  }
}

/** The advice for an editor document: the same reading the editor, the Scoring screen and the server use, so they cannot drift apart. */
export function readinessFromDoc(brief: Pick<Brief, 'checks'> & { locale?: Brief['locale'] }, doc: PMNode, meta: PageMeta = { title: '', description: '' }): Readiness {
  return readiness(brief, blocksFromDoc(doc), meta, tablesInDoc(doc), listsInDoc(doc))
}

/**
 * Advice on how easy a draft is to quote in AI search answers. Advice only: it
 * gives no number, nothing here changes `score()`, and nothing from `score()` is
 * read here. `tables` and `lists` are how many tables and non-empty list items
 * the draft has (see `tablesInDoc` and `listsInDoc`): the blocks alone cannot
 * always tell.
 */
export function readiness(brief: Pick<Brief, 'checks'> & { locale?: Brief['locale'] }, given: Block[], meta: PageMeta = { title: '', description: '' }, tables = 0, lists = 0): Readiness {
  // A blank block is no block, as blocksFromDoc already treats it, so blocks passed in directly read the same as a document.
  const blocks = given.filter((b) => b.type === 'image' || b.text.trim() !== '')
  const english = !brief.locale || brief.locale.language.toLowerCase().startsWith('en')
  const checks = [answerFirst(blocks, english), sections(blocks), questionHeadings(blocks, english), listsOrTables(blocks, tables, lists), titleAndDescription(brief, meta)]
  return { scorer: SCORER_VERSION, checks }
}
