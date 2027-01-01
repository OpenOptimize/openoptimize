import { compile, countTokens, hasAllTokens, tokenizeBlocks, type Matcher } from './match.ts'
import { reading } from './reading.ts'
import { BREAK, tokenize } from './tokenize.ts'
import type { Action, Block, Brief, CheckResult, Guide, PageMeta, Result, Shape, Status, TermResult } from './types.ts'

export const SCORER_VERSION = '0.12.0'

/** How quickly credit saturates. See docs/methodology/scoring.md. */
export const K = 2

/**
 * Coverage credit for using a term `count` times when the target range starts
 * at `min`. A saturating curve of the BM25 family, rescaled so that reaching
 * the bottom of the range earns full credit: the first uses count most.
 * Only + - * / are used, so every JavaScript engine returns the same bits.
 */
export function credit(count: number, min: number): number {
  if (count <= 0) return 0
  const floor = Math.max(1, min)
  if (count >= floor) return 1
  return (count / (count + K)) / (floor / (floor + K))
}

export function status(count: number, min: number, max: number): Status {
  if (count <= 0) return 'missing'
  if (count < min) return 'low'
  if (count > max) return 'over'
  return 'ok'
}

const plural = (n: number, one: string, many = one + 's') => (n === 1 ? one : many)

/**
 * The block counts the structure checks look at. The brief builder asks for
 * these too, so a range and the draft's count are always counted the same way.
 * A paragraph in a list or a quote is not a paragraph here.
 */
export function shape(blocks: Block[]): Shape {
  let subheadings = 0
  let paragraphs = 0
  let images = 0
  for (const b of blocks) {
    if (b.type === 'h2' || b.type === 'h3') subheadings++
    else if (b.type === 'p') paragraphs++
    else if (b.type === 'image') images++
  }
  return { subheadings, paragraphs, images }
}

/** A check that a count sits in a range, worded for the count it is about. */
function rangeCheck(c: { id: string; min: number; max: number }, have: number, one: string, tooMany: string, gain: number): CheckResult {
  const name = one.charAt(0).toUpperCase() + one.slice(1) + 's'
  const target = c.min === c.max ? `${c.min}` : c.min <= 0 ? `up to ${c.max}` : `${c.min} to ${c.max}`
  const short = c.min - have
  const over = have - c.max
  return {
    id: c.id,
    label: `${name}: ${target} (this draft has ${have})`,
    fix: short > 0 ? `Add ${short} more ${plural(short, one)}` : `${tooMany} ${over} ${plural(over, one)}`,
    pass: short <= 0 && over <= 0,
    gain,
  }
}

/**
 * General length guides, in characters, for a brief that has no length checks
 * of its own: about what a search result shows before it cuts a title or
 * description short. They guide the writer and are never scored.
 */
export const TITLE_GUIDE: Guide = { min: 30, max: 60 }
export const DESCRIPTION_GUIDE: Guide = { min: 120, max: 160 }

/**
 * The length of an SEO title or meta description as the checks count it:
 * outer space dropped, each run of space counted once, and each character
 * once however many bytes it takes, with accents composed (NFC) so an "é"
 * typed one way or another counts the same. The brief builder measures the
 * ranking pages' titles and descriptions with this too.
 */
export function chars(text: string): number {
  return [...text.normalize('NFC').trim().replace(/\s+/g, ' ')].length
}

/**
 * Whether the SEO title or meta description has the keyword. Unlike the older
 * keyword checks, a keyword token the scorer reads as no word at all (such as
 * "$") does not pass on its own: the keyword's own words stand in, and an
 * empty field never passes.
 */
function keywordInField(text: string, brief: Brief): boolean {
  const words = (ts: string[]) => ts.flatMap((k) => tokenize(k)).filter((t) => t !== BREAK)
  const need = words(brief.keywordTokens).length ? words(brief.keywordTokens) : words([brief.keyword])
  if (!need.length) return false
  const have = new Set(tokenize(text))
  return need.every((t) => have.has(t))
}

/** The lengths to aim for: the brief's own when it checks them, otherwise the general guides. */
export function guides(brief: Pick<Brief, 'checks'>): { title: Guide; description: Guide; scored: boolean } {
  const title = brief.checks.find((c) => c.kind === 'seo_title_length')
  const description = brief.checks.find((c) => c.kind === 'description_length')
  return {
    title: title ? { min: title.min, max: title.max, general: Boolean(title.general) } : { ...TITLE_GUIDE, general: true },
    description: description ? { min: description.min, max: description.max, general: Boolean(description.general) } : { ...DESCRIPTION_GUIDE, general: true },
    scored: Boolean(title || description),
  }
}

/** A length check on the SEO title or the meta description. */
function lengthCheck(c: { id: string; min: number; max: number }, have: number, what: string, a: string, gain: number): CheckResult {
  const target = c.min === c.max ? `${c.min}` : `${c.min} to ${c.max}`
  const short = c.min - have
  const over = have - c.max
  return {
    id: c.id,
    label: `${what.charAt(0).toUpperCase() + what.slice(1)} length: ${target} characters (this one has ${have})`,
    fix:
      have === 0
        ? `Write ${a} ${what} of ${target} characters`
        : short > 0
          ? `Lengthen the ${what} by ${short} ${plural(short, 'character')}`
          : `Shorten the ${what} by ${over} ${plural(over, 'character')}`,
    pass: short <= 0 && over <= 0,
    gain,
  }
}

const matchers = new WeakMap<Brief, Matcher>()
export function matcherFor(brief: Brief): Matcher {
  let m = matchers.get(brief)
  if (!m) matchers.set(brief, (m = compile(brief.terms)))
  return m
}

/** Count every brief term in a document. The brief builder uses this too. */
export function countTerms(brief: Pick<Brief, 'terms'> & object, blocks: Block[]): number[] {
  const m = 'keyword' in brief ? matcherFor(brief as Brief) : compile(brief.terms)
  return countTokens(m, tokenizeBlocks(blocks))
}

/**
 * Score a draft. `meta` is the SEO title and meta description written beside
 * it; only their own checks read them, so a brief without those checks scores
 * the same with or without them.
 */
export function score(brief: Brief, blocks: Block[], meta: PageMeta = { title: '', description: '' }): Result {
  const tokens = tokenizeBlocks(blocks)
  const counts = countTokens(matcherFor(brief), tokens)
  const w = brief.weights
  const totalWeight = brief.terms.reduce((s, t) => s + t.weight, 0) || 1

  let cov = 0
  let use = 0
  const terms: TermResult[] = brief.terms.map((t, i) => {
    const count = counts[i]!
    const st = status(count, t.min, t.max)
    const c = credit(count, t.min)
    const inRange = st === 'ok' ? 1 : st === 'missing' ? 0 : 0.5
    cov += t.weight * c
    use += t.weight * inRange
    const gain = (100 * t.weight * (w.coverage * (1 - c) + w.usage * (1 - inRange))) / totalWeight
    return { id: t.id, count, status: st, credit: c, inRange, gain }
  })

  const title = blocks.find((b) => b.type === 'h1')?.text ?? ''
  const intro = firstWords(blocks, 100)
  const subheads = blocks.filter((b) => b.type === 'h2' || b.type === 'h3')
  const counted = shape(blocks)
  const termsInSubheads = subheads.length ? countTokens(matcherFor(brief), tokenizeBlocks(subheads)).filter((n) => n > 0).length : 0
  const kw = brief.keyword
  // Briefs built before checks carried weights have none: each counts 1.
  const checkWeight = (c: { weight?: number }) => c.weight ?? 1
  const checkTotal = brief.checks.reduce((s, c) => s + checkWeight(c), 0)
  const pointsFor = (c: { weight?: number }) => (checkTotal ? (100 * w.structure * checkWeight(c)) / checkTotal : 0)

  const checks: CheckResult[] = brief.checks.map((c) => {
    switch (c.kind) {
      case 'keyword_in_title':
        return { id: c.id, label: 'Keyword in the title', fix: `Put "${kw}" in the title`, pass: hasAllTokens(title, brief.keywordTokens), gain: pointsFor(c) }
      case 'keyword_in_intro':
        return { id: c.id, label: 'Keyword in the first 100 words', fix: `Mention "${kw}" in your opening paragraph`, pass: hasAllTokens(intro, brief.keywordTokens), gain: pointsFor(c) }
      case 'min_subheadings': {
        const short = c.min - subheads.length
        return { id: c.id, label: `At least ${c.min} ${plural(c.min, 'subheading')}`, fix: `Add ${short} more ${plural(short, 'subheading')}`, pass: short <= 0, gain: pointsFor(c) }
      }
      case 'terms_in_subheadings': {
        const short = c.min - termsInSubheads
        return { id: c.id, label: `Brief terms in subheadings (${c.min} or more)`, fix: `Work ${short} more brief ${plural(short, 'term')} into your subheadings`, pass: short <= 0, gain: pointsFor(c) }
      }
      case 'subheading_range':
        return rangeCheck(c, counted.subheadings, 'subheading', 'Remove', pointsFor(c))
      case 'paragraph_range':
        return rangeCheck(c, counted.paragraphs, 'paragraph', 'Merge or cut', pointsFor(c))
      case 'image_range':
        return rangeCheck(c, counted.images, 'image', 'Remove', pointsFor(c))
      case 'keyword_in_seo_title':
        return { id: c.id, label: 'Keyword in the SEO title', fix: `Put "${kw}" in the SEO title`, pass: keywordInField(meta.title, brief), gain: pointsFor(c) }
      case 'seo_title_length':
        return lengthCheck(c, chars(meta.title), 'SEO title', 'an', pointsFor(c))
      case 'keyword_in_description':
        return { id: c.id, label: 'Keyword in the meta description', fix: `Mention "${kw}" in the meta description`, pass: keywordInField(meta.description, brief), gain: pointsFor(c) }
      case 'description_length':
        return lengthCheck(c, chars(meta.description), 'meta description', 'a', pointsFor(c))
    }
  })
  for (const c of checks) if (c.pass) c.gain = 0

  const coverage = cov / totalWeight
  const usage = use / totalWeight
  const passed = brief.checks.reduce((s, c, i) => s + (checks[i]!.pass ? checkWeight(c) : 0), 0)
  const structure = checkTotal ? passed / checkTotal : 1
  const total = w.coverage + w.usage + w.structure || 1
  const value = Math.round((100 * (w.coverage * coverage + w.usage * usage + w.structure * structure)) / total)

  const n = brief.competitors.filter((c) => !c.excluded).length
  const actions: Action[] = []
  brief.terms.forEach((t, i) => {
    const r = terms[i]!
    if (r.status === 'ok') return
    const short = t.min - r.count
    actions.push({
      id: t.id,
      termId: t.id,
      gain: r.gain,
      text: r.status === 'missing' ? `Cover "${t.term}"` : r.status === 'low' ? `Use "${t.term}" ${short} more ${plural(short, 'time')}` : `Ease off "${t.term}"`,
      detail:
        r.status === 'over'
          ? `${r.count} uses. Ranking pages typically use it ${t.min === t.max ? t.min : `${t.min} to ${t.max}`} ${plural(t.max, 'time')}.`
          : `${t.usedBy} of ${n} ranking pages use it${t.inHeadings > 1 ? `, ${t.inHeadings} in a heading` : ''}.`,
    })
  })
  for (const c of checks) if (!c.pass) actions.push({ id: c.id, gain: c.gain, text: c.fix, detail: 'Structure check.' })
  // Ties break on id so the order never depends on the engine's sort.
  actions.sort((a, b) => b.gain - a.gain || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))

  return {
    scorer: SCORER_VERSION,
    score: value,
    coverage,
    usage,
    structure,
    weights: w,
    terms,
    checks,
    actions,
    words: tokens.reduce((s, t) => s + (t === BREAK ? 0 : 1), 0),
    subheadings: counted.subheadings,
    paragraphs: counted.paragraphs,
    images: counted.images,
    // Measured, never scored: nothing above reads it.
    reading: reading(blocks),
  }
}

/** The first `limit` words of body text, skipping headings. */
function firstWords(blocks: Block[], limit: number): string {
  const out: string[] = []
  let n = 0
  for (const b of blocks) {
    if (b.type === 'h1' || b.type === 'h2' || b.type === 'h3') continue
    out.push(b.text)
    n += tokenize(b.text).filter((t) => t !== BREAK).length
    if (n >= limit) break
  }
  return out.join('\n')
}
