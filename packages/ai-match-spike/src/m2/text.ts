// Text normalisation for spike 2 (#206): numbers, units, ranges, spelling and
// stems, so a fact and a sentence that say the same thing in slightly different
// words compare equal. Deterministic and offline. Throwaway spike code.
import { stemmer } from 'stemmer'

// --- Sentences and windows -------------------------------------------------

/** Same split as spike 1: terminal punctuation, or a line break. */
export function splitSentences(text: string): string[] {
  return text
    .split(/(?<=[.!?])\s+|\s*\n\s*/)
    .map((s) => s.trim())
    .filter(Boolean)
}

export interface Window {
  /** Sentence numbers in the draft, in order. */
  at: number[]
  text: string
}

/** Every run of 1 to `size` adjacent sentences. */
export function windowsOf(sentences: string[], size = 3): Window[] {
  const out: Window[] = []
  for (let n = 1; n <= size; n++)
    for (let i = 0; i + n <= sentences.length; i++) {
      const at = Array.from({ length: n }, (_, k) => i + k)
      out.push({ at, text: at.map((j) => sentences[j]).join(' ') })
    }
  return out
}

// --- Folding ---------------------------------------------------------------

const NUMBER_WORDS: Record<string, number> = {
  zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9,
  ten: 10, eleven: 11, twelve: 12, thirteen: 13, fourteen: 14, fifteen: 15, sixteen: 16,
  seventeen: 17, eighteen: 18, nineteen: 19, twenty: 20, thirty: 30, forty: 40, fifty: 50,
  sixty: 60, seventy: 70, eighty: 80, ninety: 90, hundred: 100, dozen: 12,
}
const TENS = ['twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety']
const UNIT_WORD = '(second|sec|minute|min|hour|hr|day|night|week|month|year|time)s?'

/** Lower case, plain dashes and quotes, numbers in words as digits. */
export function fold(text: string): string {
  let s = text.normalize('NFKC').toLowerCase()
  s = s.replace(/[‐‑‒–—―−]/g, '-').replace(/[’‘`]/g, "'").replace(/[“”]/g, '"')
  s = s.replace(/½/g, ' 0.5').replace(/¼/g, ' 0.25').replace(/¾/g, ' 0.75')
  s = s.replace(/(\d),(\d{3})\b/g, '$1$2')
  s = s.replace(/(\d)\s*(?:°|º|degrees?)\s*c(?:elsius)?\b/g, '$1 °c').replace(/(\d)\s*(?:°|º|degrees?)\s*f(?:ahrenheit)?\b/g, '$1 °f')
  s = s.replace(/\bhalf an? hour\b/g, '30 minutes').replace(/\ban? hour and a half\b/g, '90 minutes')
  s = s.replace(/\b(\d+(?:\.\d+)?) and a half\b/g, (_, n) => String(Number(n) + 0.5))
  s = s.replace(/\bhalf\b/g, '0.5').replace(/\ba quarter\b/g, '0.25')
  s = s.replace(/\btwice\b/g, '2 times').replace(/\bonce\b(?=\s+(?:a|an|per|every)\b)/g, '1 time')
  s = s.replace(/\ba couple of\b/g, '2').replace(/\ba few\b/g, 'few')
  for (const t of TENS)
    s = s.replace(new RegExp(`\\b${t}[- ](one|two|three|four|five|six|seven|eight|nine)\\b`, 'g'), (_, u) => String(NUMBER_WORDS[t] + NUMBER_WORDS[u]))
  s = s.replace(/\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen)\b/g, (w) => String(NUMBER_WORDS[w]))
  // "an hour", "a week": the article is a count of one. Not after another amount
  // ("7 hours a night" is a rate), and never "per", "every" or "each".
  s = s.replace(new RegExp(`(?<!${UNIT_WORD}\\s+)\\b(?:an?)\\s+(?=${UNIT_WORD}\\b)`, 'g'), '1 ')
  return s
}

// --- Spelling --------------------------------------------------------------

// Australian and British spellings folded to one form. Applied to both sides, so
// an odd fold ("hour" kept, "colour" to "color") can only merge, never split.
const SPELLING: Record<string, string> = {
  mould: 'mold', moulds: 'molds', mouldy: 'moldy', tyre: 'tire', tyres: 'tires', aluminium: 'aluminum',
  grey: 'gray', programme: 'program', cheque: 'check', kerb: 'curb', plough: 'plow', sceptic: 'skeptic',
  pyjamas: 'pajamas', storey: 'story', jewellery: 'jewelry', manoeuvre: 'maneuver', fibre: 'fiber',
  litre: 'liter', litres: 'liters', metre: 'meter', metres: 'meters', centre: 'center', centres: 'centers',
  millilitre: 'milliliter', millilitres: 'milliliters', centimetre: 'centimeter', centimetres: 'centimeters',
  kilometre: 'kilometer', kilometres: 'kilometers', defence: 'defense', licence: 'license', practise: 'practice',
  oesophagus: 'esophagus', paediatric: 'pediatric', anaemia: 'anemia', haemoglobin: 'hemoglobin',
  aeroplane: 'airplane', judgement: 'judgment', ageing: 'aging', catalogue: 'catalog', dialogue: 'dialog',
}
const OUR_KEEP = new Set(['hour', 'hours', 'four', 'pour', 'pours', 'poured', 'pouring', 'your', 'yours', 'tour', 'flour', 'sour', 'our', 'ours', 'devour', 'scour', 'scours', 'scoured', 'scouring', 'detour', 'contour'])

export function spelling(word: string): string {
  if (SPELLING[word]) return SPELLING[word]
  let w = word
  if (w.length >= 5 && !OUR_KEEP.has(w)) w = w.replace(/our(s|ed|ing|ful|less|ite|ites)?$/, 'or$1')
  w = w.replace(/is(e|ed|es|ing|ation|ations|er|ers)$/, (m, end) => (w.length >= 6 ? 'iz' + end : m))
  w = w.replace(/ys(e|ed|es|ing)$/, 'yz$1')
  w = w.replace(/([^l])ll(ed|ing|er|ers)$/, '$1l$2')
  return w
}

// --- Words -----------------------------------------------------------------

// Function words plus a few that appear in almost any how-to sentence.
const STOP = new Set(
  ('a an the and or but if then than so as of in on at to for from by with without into onto over under about after before ' +
    'is are was were be been being am do does did done doing have has had having can could should would will shall may might must ' +
    'it its this that these those there here which who whom whose what when where why how all any both each every few more most ' +
    'other some such no nor only own same too very just also not up down out off again further once s t ' +
    'i you he she we they me him her us them my your his our their yours ours theirs myself yourself itself themselves ' +
    'get gets got make makes made use uses used using need needs needed help helps keep keeps one ones thing things way ways ' +
    'like well even still much many usually typically generally often can\'t don\'t won\'t isn\'t aren\'t it\'s you\'re').split(/\s+/),
)
const NEGATIONS = new Set(['not', 'no', 'never', 'avoid', 'avoids', 'avoiding', 'without', "don't", "doesn't", "didn't", "isn't", "aren't", "can't", "cannot", "won't", "shouldn't", 'nor', 'none', 'neither', 'instead'])

export function isNegation(word: string): boolean {
  return NEGATIONS.has(word)
}

/** Raw word tokens of folded text, numbers kept whole. */
export function words(folded: string): string[] {
  return folded.match(/°[cf]|\d+(?:\.\d+)?|[a-z][a-z']*/g) ?? []
}

const stemCache = new Map<string, string>()
export function stemOf(word: string): string {
  let s = stemCache.get(word)
  if (s === undefined) {
    s = stemmer(spelling(word.replace(/'s$/, '')))
    stemCache.set(word, s)
  }
  return s
}

/** Content stems of a text: folded, stop words dropped, spelling folded, stemmed. Numbers dropped (see quantities). */
export function contentStems(text: string): string[] {
  return words(fold(text))
    .filter((w) => !/^\d/.test(w) && !w.startsWith('°') && !STOP.has(w) && !NEGATIONS.has(w) && w.length > 1)
    .map(stemOf)
}

export function hasNegation(text: string): boolean {
  return words(fold(text)).some(isNegation)
}

// --- Quantities ------------------------------------------------------------

export type Dim = 'time' | 'temp' | 'length' | 'volume' | 'mass' | 'percent' | 'money' | 'times' | 'count'
export interface Quantity {
  lo: number
  hi: number
  dim: Dim
}

// Unit word -> dimension and its size in the dimension's base unit.
const UNITS: [RegExp, Dim, number][] = [
  [/^(seconds?|secs?)$/, 'time', 1 / 60],
  [/^(minutes?|mins?)$/, 'time', 1],
  [/^(hours?|hrs?|h)$/, 'time', 60],
  [/^(days?|nights?)$/, 'time', 1440],
  [/^weeks?$/, 'time', 10080],
  [/^months?$/, 'time', 43800],
  [/^(years?|yrs?)$/, 'time', 525600],
  [/^°c$/, 'temp', 1],
  [/^°f$/, 'temp', NaN],
  [/^(mm|millimet(er|re)s?)$/, 'length', 1],
  [/^(cm|centimet(er|re)s?)$/, 'length', 10],
  [/^(m|met(er|re)s?)$/, 'length', 1000],
  [/^(inch|inches)$/, 'length', 25.4],
  [/^(ml|millilit(er|re)s?)$/, 'volume', 1],
  [/^(l|lit(er|re)s?)$/, 'volume', 1000],
  [/^cups?$/, 'volume', 250],
  [/^(tablespoons?|tbsp)$/, 'volume', 20],
  [/^(teaspoons?|tsp)$/, 'volume', 5],
  [/^(g|grams?)$/, 'mass', 1],
  [/^(kg|kilograms?|kilos?)$/, 'mass', 1000],
  [/^(lb|lbs|pounds?)$/, 'mass', 453.6],
  [/^(%|percent)$/, 'percent', 1],
  [/^times?$/, 'times', 1],
]

function unitOf(word: string | undefined): [Dim, number] | null {
  if (!word) return null
  for (const [re, dim, size] of UNITS) if (re.test(word)) return [dim, size]
  return null
}

const toBase = (n: number, size: number, unitWord: string): number => (unitWord === '°f' ? Math.round(((n - 32) * 5) / 9) : n * size)

/**
 * Every amount in a text, as a range in the base unit of its dimension. "1-2 hours",
 * "1 - 2 hours", "1 to 2 hours", "between 1 and 2 hours" and "30 minutes to 1 hour" are
 * ranges; "1 hour 20 minutes" and "1 hour and 30 minutes" are one amount; a lone number
 * is a range of one value. "2 or 3" is read as a range too: for coverage, a draft that
 * says 2 or 3 says something inside it.
 */
export function quantities(text: string): Quantity[] {
  const f = fold(text)
    .replace(/\bper cent\b/g, 'percent')
    .replace(/(\d)\s*-\s*(?=\d)/g, '$1 to ')
    // "1 hour-1 day": a dash after a number and its unit joins a range too.
    .replace(new RegExp(`(\\d\\s*${UNIT_WORD})\\s*-\\s*(?=\\d)`, 'g'), '$1 to ')
    .replace(/(\d)%/g, '$1 %')
    .replace(/\$\s*(\d)/g, '$ $1')
  // A dash before a number that does not follow a number or word is a minus sign: "-5 °C".
  const toks = f.match(/°[cf]|\$|%|(?:(?<![\w.])-)?\d+(?:\.\d+)?|[a-z]+/g) ?? []
  const num = (k: number) => /^-?\d/.test(toks[k] ?? '')
  const out: Quantity[] = []
  for (let i = 0; i < toks.length; i++) {
    if (!num(i)) continue
    const money = toks[i - 1] === '$'
    const a = Number(toks[i])
    let b = a
    let j = i + 1
    let unitA: string | undefined
    // "30 minutes to 1 hour": a unit on each end.
    if (unitOf(toks[j])) unitA = toks[j++]
    const joins = toks[j] === 'to' || toks[j] === 'or' || (toks[j] === 'and' && toks[i - 1] === 'between')
    const ranged = joins && num(j + 1)
    if (ranged) {
      b = Number(toks[j + 1])
      j += 2
    }
    const unitB = ranged || !unitA ? toks[j] : undefined
    const ub = unitOf(unitB)
    const ua = unitA ? unitOf(unitA) : null
    let q: Quantity
    if (money) q = { lo: a, hi: b, dim: 'money' }
    else if (ub && (!ua || ua[0] === ub[0])) {
      const sa = ua ?? ub
      q = { lo: toBase(a, sa[1], unitA ?? unitB!), hi: toBase(b, ub[1], unitB!), dim: ub[0] }
      j += 1
    } else if (ua) q = { lo: toBase(a, ua[1], unitA!), hi: toBase(b, ua[1], unitA!), dim: ua[0] }
    else q = { lo: a, hi: b, dim: 'count' }
    if (q.lo > q.hi) [q.lo, q.hi] = [q.hi, q.lo]
    // "1 hour 20 minutes", "1 hour and 30 minutes": a smaller unit of the same kind adds on.
    if (!ranged && q.dim === 'time') {
      const k = toks[j] === 'and' ? j + 1 : j
      const next = num(k) ? unitOf(toks[k + 1]) : null
      const size = unitOf(unitA ?? unitB)?.[1] ?? 0
      if (next && next[0] === 'time' && next[1] < size) {
        const add = Number(toks[k]) * next[1]
        q = { lo: q.lo + add, hi: q.hi + add, dim: 'time' }
        j = k + 2
      }
    }
    out.push(q)
    i = j - 1
  }
  return out
}

/**
 * Whether a draft amount agrees with a fact amount: same dimension, and a single
 * value sits inside the other's range, or two ranges share more than an end point
 * ("4 to 6 hours" does not agree with "6 to 8 hours").
 */
export function agrees(fact: Quantity, draft: Quantity): boolean {
  if (fact.dim !== draft.dim) return false
  const lo = Math.max(fact.lo, draft.lo)
  const hi = Math.min(fact.hi, draft.hi)
  const point = fact.lo === fact.hi || draft.lo === draft.hi
  // A little slack for a single measured value only, so a converted °F or inch still agrees.
  // Counts, percentages and money must match exactly: a score of 664 is not 661.
  const slack = ['count', 'percent', 'money', 'times'].includes(fact.dim) ? 0 : 0.005 * Math.max(Math.abs(fact.hi), Math.abs(draft.hi))
  return point ? lo <= hi + 1e-9 + slack : hi - lo > 1e-9
}

// --- Opposites -------------------------------------------------------------

// General opposites, not chosen for any keyword. A passage that has the opposite of
// a fact's word and not the word itself says something else.
const OPPOSITE_PAIRS: [string, string][] = [
  ['fast', 'slow'], ['faster', 'slower'], ['quick', 'slow'], ['quickly', 'slowly'], ['quicker', 'slower'],
  ['more', 'less'], ['more', 'fewer'], ['increase', 'decrease'], ['increase', 'reduce'], ['high', 'low'],
  ['higher', 'lower'], ['warm', 'cold'], ['warmer', 'colder'], ['hot', 'cold'], ['long', 'short'],
  ['longer', 'shorter'], ['before', 'after'], ['safe', 'unsafe'], ['good', 'bad'], ['better', 'worse'],
  ['always', 'never'], ['accelerate', 'slow'], ['speed', 'slow'], ['extend', 'shorten'], ['wet', 'dry'],
  ['hard', 'soft'], ['thick', 'thin'], ['thicker', 'thinner'], ['large', 'small'], ['larger', 'smaller'],
  ['early', 'late'], ['earlier', 'later'], ['add', 'remove'], ['open', 'close'], ['on', 'off'],
  ['hot', 'cool'], ['harmful', 'harmless'], ['effective', 'ineffective'], ['recommended', 'discouraged'],
]
const OPPOSITE = new Map<string, Set<string>>()
for (const [a, b] of OPPOSITE_PAIRS)
  for (const [x, y] of [[a, b], [b, a]]) {
    const sx = stemOf(x)
    if (!OPPOSITE.has(sx)) OPPOSITE.set(sx, new Set())
    OPPOSITE.get(sx)!.add(stemOf(y))
  }

/** Stems of every word in a text, stop words kept (opposites include "more", "on"). */
export function allStems(text: string): Set<string> {
  return new Set(words(fold(text)).filter((w) => !/^\d/.test(w)).map(stemOf))
}

/** A fact word whose opposite the passage has, while it lacks the word itself. */
export function oppositeIn(fact: Set<string>, passage: Set<string>): string | null {
  for (const s of fact) {
    if (passage.has(s)) continue
    for (const o of OPPOSITE.get(s) ?? []) if (passage.has(o) && !fact.has(o)) return s
  }
  return null
}
