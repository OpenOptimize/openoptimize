// The AI answers a brief keeps (decision 0043), read to show where a fact came from and which
// ranking pages the answers cite. All of it is text from outside: only http(s) addresses become
// links, and a brief built by any version still opens.
import type { Brief } from '@openoptimize/scorer'
import { engineName, engineOf } from './facts'

export type Cited = { url: string; title: string }
export type Answer = { id: string; engine: string; /** Which of the engine's answers it is, when it gave more than one. */ n: number | null; text: string; asked: string | null; cited: Cited[] }
/** What an answer said. Only words the answer holds are `exact`; the rest were put together from it, and must not be shown as its words. */
export type Quote = { text: string; exact: boolean; /** The headings the words were under, where they need them to make sense. */ under: string[] }
/** One answer behind a fact, with what it said when the brief kept that. */
export type Said = Answer & { quote: Quote | null }
export type SaidFact = { fact: string; said: Said[] }

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const records = (v: unknown) => (Array.isArray(v) ? v : []).filter(isRecord)
const text = (v: unknown) => (typeof v === 'string' ? v : '')
const aiOf = (brief: Brief) => {
  const ai = (brief as Brief & { ai?: unknown }).ai
  return isRecord(ai) ? ai : {}
}

function webAddress(url: string): URL | null {
  try {
    const at = new URL(url)
    return at.protocol === 'https:' || at.protocol === 'http:' ? at : null
  } catch {
    return null
  }
}

export function answersOf(brief: Brief): Answer[] {
  return records(aiOf(brief).samples).flatMap((s) => {
    const id = text(s.id)
    if (!id) return []
    const seen = new Set<string>()
    const cited = records(s.citations).flatMap((c) => {
      const key = pageKey(text(c.url))
      if (key === null || seen.has(key)) return []
      seen.add(key)
      return [{ url: text(c.url), title: text(c.title).trim() }]
    })
    const n = /-(\d+)$/.exec(id)
    return [{ id, engine: engineName(text(s.source) || engineOf(id)), n: n ? Number(n[1]) : null, text: text(s.text), asked: Number.isNaN(Date.parse(text(s.asked))) ? null : text(s.asked), cited }]
  })
}

function quoteOf(v: unknown): Quote | null {
  if (!isRecord(v) || !text(v.text)) return null
  return { text: text(v.text), exact: v.exact === true, under: (Array.isArray(v.under) ? v.under : []).map(text).filter(Boolean) }
}

/** Each fact with its own answers: a point can group facts that differ, so an answer to one may not say another. */
export function saidBy(brief: Brief, facts: string[]): SaidFact[] {
  const all = answersOf(brief)
  return facts.flatMap((fact) => {
    const from = records(aiOf(brief).facts).find((f) => text(f.text) === fact)
    const ids: unknown[] = Array.isArray(from?.samples) ? from.samples : []
    const quotes = isRecord(from?.quotes) ? from.quotes : {}
    const said = all.filter((a) => ids.includes(a.id)).map((a) => ({ ...a, quote: Object.hasOwn(quotes, a.id) ? quoteOf(quotes[a.id]) : null }))
    return said.length > 0 ? [{ fact, said }] : []
  })
}

export type Asking = { engine: string; /** How many answers the build wanted. Null for the AI Overview, which comes with the search. */ wanted: number | null; answered: number }
export type HowFound = { engines: Asking[]; answers: number; /** How many of the answers say when they were given, and the first and last of those days. */ dated: number; from: string | null; to: string | null }

/** What the build wanted and what came back. A brief lists a request that failed the same way whether or not
 * it was ever sent, so this never says how many were. One listed twice (answered, but not saved) counts once. */
export function howFound(brief: Brief): HowFound {
  const answers = answersOf(brief)
  const engines = new Map<string, Asking>()
  const row = (engine: string, searched: boolean) => {
    const found = engines.get(engine) ?? { engine, wanted: searched ? null : 0, answered: 0 }
    engines.set(engine, found)
    return found
  }
  for (const a of answers) {
    const r = row(a.engine, a.id === 'ai_overview')
    if (r.wanted !== null) r.wanted += 1
    r.answered += 1
  }
  const { failed, unanswered } = aiOf(brief)
  const silent = new Set([...records(failed).map((f) => text(f.id)), ...(Array.isArray(unanswered) ? unanswered : []).map(text)])
  for (const id of silent) {
    if (!id || answers.some((a) => a.id === id)) continue
    const r = row(engineName(engineOf(id)), id === 'ai_overview')
    if (r.wanted !== null) r.wanted += 1
  }
  const days = answers.flatMap((a) => (a.asked ? [a.asked] : [])).sort()
  return { engines: [...engines.values()], answers: answers.length, dated: days.length, from: days[0] ?? null, to: days.at(-1) ?? null }
}

// What sites and engines add to an address to follow a visit. None of it picks the page.
const TRACKING = /^(utm_.+|gclid|gbraid|wbraid|gad_source|gad_campaignid|gclsrc|dclid|srsltid|fbclid|msclkid|yclid|ttclid|twclid|igshid|mc_cid|mc_eid|_hsenc|_hsmi|_ga|_gl)$/i

const bare = (at: URL, query: string) => `${at.host.replace(/^www\./, '')}${at.pathname.replace(/\/+$/, '')}${query && `?${query}`}`

/** What two addresses of one page share. An address less what does not change the page: http or https, `www`, a trailing slash, a fragment and tracking. Null when it is no web page. */
export function pageKey(url: string): string | null {
  const at = webAddress(url)
  if (at === null) return null
  // Read and written again: the search results spell a space "+" where an answer may have "%20".
  const kept = [...at.searchParams].filter(([name]) => !TRACKING.test(name))
    // By name alone: the order of one name given twice can pick the page.
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
  return bare(at, new URLSearchParams(kept).toString())
}

const citing = new WeakMap<Brief, Map<string, string[]>>()

/** The AI products whose answers cite a page, each once. */
export function citedBy(brief: Brief, url: string): string[] {
  let map = citing.get(brief)
  if (!map) {
    map = new Map()
    for (const a of answersOf(brief)) {
      for (const c of a.cited) {
        const key = pageKey(c.url)!
        const engines = map.get(key) ?? []
        if (!engines.includes(a.engine)) map.set(key, [...engines, a.engine])
      }
    }
    citing.set(brief, map)
  }
  return map.get(pageKey(url) ?? '') ?? []
}

/** An address as it is read: no scheme, `www`, tracking or fragment, and the rest as it was written. */
export function shownAddress(url: string): string {
  const at = webAddress(url)
  return at ? bare(at, at.search.slice(1).split('&').filter((p) => p && !TRACKING.test(p.split('=')[0]!)).join('&')) : url
}

/** An answer without its markdown, for reading. Links keep their words. */
export function plainAnswer(markdown: string): string {
  return markdown
    .replace(/`?\s*\[Highlight (?:start|end)\]\s*`?/g, ' ')
    .replace(/\[\[\d+\]\]\([^)\n]*\)/g, '')
    .replace(/!\[[^\]\n]*\]\([^)\n]*\)/g, '')
    .replace(/\[([^\]\n]*)\]\([^)\n]*\)/g, '$1')
    .replace(/^[ \t]*#{1,6}[ \t]+/gm, '')
    .replace(/^([ \t]*)[*+-][ \t]+/gm, '$1• ')
    .replace(/\*\*|__|`/g, '')
    .replace(/\\([!-/:-@[-`{-~])/g, '$1')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}
