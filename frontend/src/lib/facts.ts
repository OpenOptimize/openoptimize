// The facts AI answers repeat for a brief's keyword (decision 0043), read from the brief as
// built, and the writer's own ticks on them (decision 0049). Nothing here matches a fact
// against the draft, and nothing here is scored.
import type { Brief } from '@openoptimize/scorer'

export type Fact = { id: string; text: string; sources: string[]; answers: number }

/** The brief's facts, and whether the build collected AI answers at all (builder 0.8.0 and later). */
export type Facts = { collected: boolean; facts: Fact[] }

const ENGINES: Record<string, string> = {
  chat_gpt: 'ChatGPT',
  perplexity: 'Perplexity',
  gemini: 'Gemini',
  claude: 'Claude',
  ai_overview: 'AI Overview',
  ai_mode: 'AI Mode',
}

/** An answer's source as people know it. One this list does not know is shown as it came. */
export const engineName = (id: string) => ENGINES[id] ?? id

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

export function factsOf(brief: Brief): Facts {
  // `ai` is evidence the builder stores beside the brief; the scorer's own type leaves it out.
  const ai = (brief as Brief & { ai?: unknown }).ai
  if (!isRecord(ai)) return { collected: false, facts: [] }
  const raw = Array.isArray(ai.facts) ? ai.facts : []
  const facts = raw.flatMap((f): Fact[] => {
    if (!isRecord(f) || typeof f.text !== 'string' || !f.text) return []
    const sources = Array.isArray(f.sources) ? f.sources.filter((s): s is string => typeof s === 'string') : []
    const answers = Array.isArray(f.samples) ? f.samples.length : 0
    return [{ id: typeof f.id === 'string' ? f.id : f.text, text: f.text, sources, answers }]
  })
  return { collected: true, facts }
}

/** "4 of 6 ticked". A count of the writer's own ticks: never a score, and never called one. */
export function tickedSummary(facts: Fact[], ticked: string[]): string {
  if (facts.length === 0) return 'None for this brief'
  const on = new Set(ticked)
  return `${facts.filter((f) => on.has(f.text)).length} of ${facts.length} ticked`
}
