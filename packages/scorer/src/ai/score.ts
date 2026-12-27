// The AI search score (docs/decisions/0074): Coverage 70, Answer up front 20, Clear and quotable 10.
// It is separate from the content score: neither reads the other. A model's labels come in as
// they were saved, so the same labels, choices and draft always give the same number.
import { SCORER_VERSION } from '../score.ts'
import type { Block } from '../types.ts'
import type { AiTick } from './check.ts'
import { marksOf, QUOTE_WORDS, readForm, readOpening, SECTION_WORDS, TARGETS, type Form, type Opening } from './form.ts'
import { asks, pastedIn, pointsOf, type AiFact, type AiPoint, type Pasted } from './points.ts'
import { contentStems, quantities, splitSentences } from './words.ts'

/** The points each part is worth. They add up to 100. */
export type AiWeights = { coverage: number; opening: number; quotable: number }
export const AI_WEIGHTS: AiWeights = { coverage: 70, opening: 20, quotable: 10 }
/** A brief with fewer points than this shows its facts with no score. */
export const MIN_POINTS = 8
/** So does one with fewer points that answer the question than this. */
export const MIN_DIRECT = 2
/** For a question that asks for no amount: there, a point answers it only because many answers give it. */
export const MIN_DIRECT_OTHER = 1
const OPENING_SPLIT = { answer: 10, specific: 5, start: 5 } as const

/** The writer's own say on a fact, which beats the model's label. */
export type AiChoice = 'covered' | 'missing'

export type AiInput = {
  keyword: string
  /** The brief's language. The rules read English only; absent means English. */
  language?: string
  facts: AiFact[]
  /** How many AI answers the brief collected. */
  answers: number
  /** The last check's labels by the fact's text, or null when the draft has never been checked. */
  ticks: Record<string, AiTick> | null
  /** The writer's choices by the fact's text. */
  choices?: Record<string, AiChoice>
  weights?: AiWeights
}

/** `copied`: covered only by a list of facts pasted word for word, so it earns nothing. */
export type AiState = 'covered' | 'contradicted' | 'copied' | 'missing'

export type AiPointResult = AiPoint & {
  state: AiState
  /** Whose word the state is: nobody's before a check has looked for it. */
  by: 'writer' | 'model' | null
  /** The draft's sentences behind it, those still in the draft. */
  quotes: string[]
  /** Score points still to be had from it. */
  gain: number
}

export type AiCheckId = 'answer' | 'specific' | 'start' | 'headings' | 'sections' | 'sentences'
export type AiCheckResult = {
  id: AiCheckId
  part: 'opening' | 'quotable'
  name: string
  /** What it asks for and why, the same for every draft. */
  about: string
  /** What this draft has. */
  found: string
  /** What to do for the rest of its points. Empty when it has them all. */
  fix: string
  /** Share of its points earned, 0 to 1. */
  share: number
  gain: number
}

/** Why there is no score: another language, no facts, too few of them, or no check yet. */
export type AiNoScore = 'language' | 'no_facts' | 'few_facts' | 'unchecked'

export type AiScore = {
  scorer: string
  /** 0 to 100, or null with the reason in `why`. */
  score: number | null
  why: AiNoScore | null
  weights: AiWeights
  /** Each part's share, 0 to 1. Coverage is null until the draft is checked. */
  coverage: number | null
  opening: number
  quotable: number
  points: AiPointResult[]
  checks: AiCheckResult[]
  /** Sentences of the draft that disagree with what AI answers say. */
  warnings: { fact: string; quote: string }[]
  /** Three or more facts stand in the draft word for word, so those do not count. */
  pasted: boolean
}

type State = Pick<AiPointResult, 'state' | 'by' | 'quotes'>

function stateOf(p: AiPoint, input: AiInput, pasted: Pasted, here: (quote: string) => boolean): State {
  // A choice speaks for its own fact, so a similar fact the draft does cover still covers the point.
  const said = p.facts.map((fact) => {
    const choice = input.choices && Object.hasOwn(input.choices, fact) ? input.choices[fact]! : null
    const tick = input.ticks && Object.hasOwn(input.ticks, fact) ? input.ticks[fact]! : null
    return { fact, by: choice ? ('writer' as const) : ('model' as const), label: choice ?? tick?.label ?? 'missing', quotes: choice === 'missing' ? [] : (tick?.quotes ?? []).filter(here), all: tick?.quotes ?? [] }
  })
  // A fact new since the check has no label: nobody has looked for it yet.
  const checked = p.facts.some((fact) => input.ticks && Object.hasOwn(input.ticks, fact))
  const chosen = said.some((x) => x.by === 'writer')
  const covered = said.filter((x) => x.label === 'covered')
  if (covered.length) {
    // A pasted line must not earn the point through a similar fact that was not pasted, so while the
    // guard is on the model has to point at a sentence of the writer's own. When it also points at a
    // line of the list, that sentence may be beside the point, so it has to be about the fact.
    // The writer's say needs no sentence, but not for a fact that was itself pasted.
    const about = (fact: string, quote: string) => {
      const stems = new Set(contentStems(fact))
      const amounts = quantities(fact)
      return contentStems(quote).some((w) => stems.has(w)) || quantities(quote).some((q) => amounts.some((a) => a.dim === q.dim && a.lo <= q.hi && q.lo <= a.hi))
    }
    const shown = (x: (typeof said)[number]) => {
      const mine = x.quotes.filter((q) => !pasted.line(q))
      return mine.length > 0 && (!x.all.some(pasted.line) || mine.some((q) => about(x.fact, q)))
    }
    const own = covered.find((x) => !pasted.any || (!pasted.fact(x.fact) && (x.by === 'writer' || shown(x))))
    return { state: own ? 'covered' : 'copied', by: (own ?? covered[0]!).by, quotes: [...new Set(covered.flatMap((x) => x.quotes))] }
  }
  // A warning that points at no sentence in the draft helps nobody: the point is only missing.
  const against = said.filter((x) => x.label === 'contradicted').flatMap((x) => x.quotes)
  if (against.length) return { state: 'contradicted', by: 'model', quotes: [...new Set(against)] }
  return { state: 'missing', by: chosen ? 'writer' : checked ? 'model' : null, quotes: [] }
}

const plural = (n: number, one: string, many = one + 's') => (n === 1 ? one : many)
const percent = (n: number, of: number) => (of ? Math.round((100 * n) / of) : 0)
const short = (text: string) => {
  const chars = [...text.trim()]
  return `"${chars.length > 60 ? chars.slice(0, 59).join('').replace(/\s+\S*$/, '') + '…' : chars.join('')}"`
}

function openingChecks(o: Opening, worth: number): AiCheckResult[] {
  const check = (id: 'answer' | 'specific' | 'start', name: string, about: string, has: string, not: string, fix: string): AiCheckResult => {
    const line = o[id]
    return { id, part: 'opening', name, about, found: line === null ? not : `${has} ${short(line)}`, fix: line === null ? fix : '', share: line === null ? 0 : 1, gain: line === null ? (worth * OPENING_SPLIT[id]) / 20 : 0 }
  }
  return [
    check('answer', 'The first 100 words answer the question', 'A line in the first 100 words gives the kind of answer the keyword asks for: a time for "how long", a price for "cost", an instruction for "how to".', 'Found:', 'No line in the first 100 words looks like an answer.', 'Answer the question in the first 100 words'),
    check('specific', 'The first 100 words give something specific', 'A line in the first 100 words holds an amount, or the answer itself.', 'Found:', 'Nothing specific in the first 100 words.', 'Put a time, price, amount or clear step in the first 100 words'),
    check('start', 'The first line gets straight to it', 'It gives an answer or an amount, with no warm-up.', 'It opens with', 'The first line is a warm-up, or gives no answer or amount.', 'Cut the introduction and open with the answer'),
  ]
}

function quotableChecks(f: Form, worth: number): AiCheckResult[] {
  const marks = marksOf(f)
  const check = (id: 'headings' | 'sections' | 'sentences', name: string, about: string, found: string, fix: string): AiCheckResult => ({
    id, part: 'quotable', name, about, found, fix: marks[id] >= 1 ? '' : fix, share: marks[id], gain: ((1 - marks[id]) * worth) / 3,
  })
  const need = Math.ceil(TARGETS.headings * f.subheadings) - f.matching
  return [
    check(
      'headings',
      'A third of the subheadings name the topic',
      "They hold the keyword's main words. Microsoft recommends headings that say what the section is about.",
      f.subheadings ? `${f.matching} of ${f.subheadings} ${plural(f.subheadings, 'subheading')} ${f.matching === 1 ? 'does' : 'do'}.` : 'The draft has no subheadings yet.',
      f.subheadings ? `Name the topic in ${Math.max(1, need)} more ${plural(Math.max(1, need), 'subheading')}` : 'Add subheadings that name the topic',
    ),
    check(
      'sections',
      `Most of the text is in sections of ${SECTION_WORDS} words or fewer`,
      'Search systems often split a page into pieces of about this size, so a short section stays whole.',
      f.subheadings < 2 ? 'The draft needs at least two subheadings to have sections.' : `${percent(f.inShortSections, f.words)}% of the words sit in one (aim for ${Math.round(100 * TARGETS.sections)}%).`,
      f.subheadings < 2 ? 'Break the draft up with at least two subheadings' : f.long.length ? `Split the section under ${short(f.long[0]!)}${f.long.length > 1 ? `, and ${f.long.length - 1} more` : ''}` : 'Put more of the text under subheadings',
    ),
    check(
      'sentences',
      'Most sentences make sense on their own',
      `Sentences of ${QUOTE_WORDS} words or fewer that do not open with a word such as "this" or "they". A sentence quoted alone loses what those point to.`,
      f.sentences ? `${percent(f.alone, f.sentences)}% of sentences do (aim for ${Math.round(100 * TARGETS.sentences)}%).` : 'There are no sentences yet.',
      f.leaning.length ? `Name the subject, or shorten: ${short(f.leaning[0]!)}` : 'Write some full sentences',
    ),
  ]
}

export function aiScore(input: AiInput, blocks: Block[]): AiScore {
  const weights = input.weights ?? AI_WEIGHTS
  const english = !input.language || input.language.toLowerCase().startsWith('en')
  const none = { scorer: SCORER_VERSION, weights, coverage: null, opening: 0, quotable: 0, checks: [], warnings: [], pasted: false }
  if (!english) {
    // Grouping reads English too, so each fact stands alone here.
    const points = input.facts.map((f) => ({ lead: f.text, facts: [f.text], answers: new Set(f.samples).size, direct: false, weight: 1 }))
    const here = () => true
    const off: Pasted = { fact: () => false, line: () => false, any: false }
    return { ...none, score: null, why: 'language', points: points.map((p) => ({ ...p, ...stateOf(p, input, off, here), gain: 0 })) }
  }

  const text = blocks.map((b) => b.text).join('\n')
  const points = pointsOf(input.keyword, input.facts, input.answers)
  const pasted = pastedIn(text, points)
  const sentences = new Set(splitSentences(text))
  const states = points.map((p) => stateOf(p, input, pasted, (q) => sentences.has(q)))
  const all = points.reduce((n, p) => n + p.weight, 0)
  const got = points.reduce((n, p, i) => n + (states[i]!.state === 'covered' ? p.weight : 0), 0)
  const coverage = input.ticks && all ? got / all : null

  const opened = readOpening(input.keyword, blocks)
  const form = readForm(input.keyword, blocks)
  const marks = marksOf(form)
  const opening = ((opened.answer === null ? 0 : OPENING_SPLIT.answer) + (opened.specific === null ? 0 : OPENING_SPLIT.specific) + (opened.start === null ? 0 : OPENING_SPLIT.start)) / 20
  const quotable = (marks.headings + marks.sections + marks.sentences) / 3

  const why: AiNoScore | null = !points.length ? 'no_facts' : points.length < MIN_POINTS || points.filter((p) => p.direct).length < (asks(input.keyword) === 'other' ? MIN_DIRECT_OTHER : MIN_DIRECT) ? 'few_facts' : coverage === null ? 'unchecked' : null
  return {
    ...none,
    score: why || coverage === null ? null : Math.round(weights.coverage * coverage + weights.opening * opening + weights.quotable * quotable),
    why,
    coverage,
    opening,
    quotable,
    points: points.map((p, i) => ({ ...p, ...states[i]!, gain: states[i]!.state === 'covered' ? 0 : (weights.coverage * p.weight) / all })),
    checks: [...openingChecks(opened, weights.opening), ...quotableChecks(form, weights.quotable)],
    warnings: states.flatMap((s, i) => (s.state === 'contradicted' ? [{ fact: contradictedIn(points[i]!, input, s.quotes[0]!), quote: s.quotes[0]! }] : [])),
    pasted: pasted.any,
  }
}

/** The fact in a point that a sentence disagrees with. */
const contradictedIn = (p: AiPoint, input: AiInput, quote: string): string =>
  p.facts.find((f) => !(input.choices && Object.hasOwn(input.choices, f)) && input.ticks?.[f]?.label === 'contradicted' && input.ticks[f]!.quotes.includes(quote)) ?? p.lead

/** Fewer ranking pages than this say nothing about what is normal for a keyword. */
export const MIN_PAGES = 3

/** A ranking page's share of each part, 0 to 1, kept so a changed split needs no new check. */
export type AiPageParts = { coverage: number; opening: number; quotable: number }
export type AiAverage = AiPageParts & { score: number; pages: number }

/** The ranking pages' average, or null when too few could be checked. */
export function aiAverage(pages: AiPageParts[], weights: AiWeights = AI_WEIGHTS): AiAverage | null {
  if (pages.length < MIN_PAGES) return null
  const mean = (part: keyof AiPageParts) => pages.reduce((n, p) => n + p[part], 0) / pages.length
  const parts = { coverage: mean('coverage'), opening: mean('opening'), quotable: mean('quotable') }
  const score = Math.round(weights.coverage * parts.coverage + weights.opening * parts.opening + weights.quotable * parts.quotable)
  return { ...parts, score, pages: pages.length }
}
