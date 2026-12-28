// The AI answers a brief keeps (decision 0043), read to show where a fact came from and which
// ranking pages the answers cite. All of it is text from outside: only http(s) addresses become
// links, and a brief built by any version still opens.
import type { Brief } from '@openoptimize/scorer'
import { engineName, engineOf } from './facts'

export type Cited = { url: string; title: string }
export type Answer = { id: string; engine: string; /** Which of the engine's answers it is, when it gave more than one. */ n: number | null; text: string; asked: string | null; cited: Cited[] }
/** One answer behind a fact: the sentences it said it in, when the brief kept them. */
export type Said = Answer & { quotes: string[] }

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

/** The answers that said any of these facts, in the brief's order. Empty for a brief that did not keep them. */
export function saidBy(brief: Brief, facts: string[]): Said[] {
  const mine = records(aiOf(brief).facts).filter((f) => facts.includes(text(f.text)))
  return answersOf(brief).flatMap((answer) => {
    const from = mine.filter((f) => Array.isArray(f.samples) && f.samples.includes(answer.id))
    if (from.length === 0) return []
    const quotes = from.flatMap((f) => (isRecord(f.quotes) && Object.hasOwn(f.quotes, answer.id) ? [text(f.quotes[answer.id])] : [])).filter(Boolean)
    return [{ ...answer, quotes: [...new Set(quotes)] }]
  })
}

export type Asking = { engine: string; /** Null where the brief cannot say: the AI Overview comes with the search. */ asked: number | null; answered: number }
export type HowFound = { engines: Asking[]; answers: number; /** The first and last day an answer was given, where the brief kept it. */ from: string | null; to: string | null }

/** What the build asked and what came back. A request that failed was still asked. */
export function howFound(brief: Brief): HowFound {
  const answers = answersOf(brief)
  const engines = new Map<string, Asking>()
  const row = (engine: string, searched: boolean) => {
    const found = engines.get(engine) ?? { engine, asked: searched ? null : 0, answered: 0 }
    engines.set(engine, found)
    return found
  }
  for (const a of answers) {
    const r = row(a.engine, a.id === 'ai_overview')
    if (r.asked !== null) r.asked += 1
    r.answered += 1
  }
  for (const f of records(aiOf(brief).failed)) {
    const id = text(f.id)
    if (!id) continue
    const r = row(engineName(engineOf(id)), id === 'ai_overview')
    if (r.asked !== null) r.asked += 1
  }
  const days = answers.flatMap((a) => (a.asked ? [a.asked] : [])).sort()
  return { engines: [...engines.values()], answers: answers.length, from: days[0] ?? null, to: days.at(-1) ?? null }
}

// What sites and engines add to an address to follow a visit. None of it picks the page.
const TRACKING = /^(utm_.+|gclid|gbraid|wbraid|gad_source|gad_campaignid|gclsrc|dclid|srsltid|fbclid|msclkid|yclid|ttclid|twclid|igshid|mc_cid|mc_eid|_hsenc|_hsmi|_ga|_gl)$/i

/** An address less what does not change the page: http or https, `www`, a trailing slash, a fragment and tracking. Null when it is no web page. */
export function pageKey(url: string): string | null {
  const at = webAddress(url)
  if (at === null) return null
  // Read as text: writing the parameters back would change how the others are spelt.
  const kept = at.search.slice(1).split('&').filter((p) => p && !TRACKING.test(p.split('=')[0]!)).sort()
  return `${at.host.replace(/^www\./, '')}${at.pathname.replace(/\/+$/, '')}${kept.length ? `?${kept.join('&')}` : ''}`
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

/** An address as it is read: no scheme, `www`, tracking or fragment. */
export const shownAddress = (url: string) => pageKey(url) ?? url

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
