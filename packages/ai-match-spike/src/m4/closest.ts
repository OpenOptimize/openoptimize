// Which sentences of a draft to show a model for one fact, by shared words and amounts. No model, so
// the same draft always gives the same sentences. Throwaway spike code (#206).
import type { Fact } from '../m2/cases.ts'
import { prepare, type Prepared } from '../m2/lexical.ts'
import { agrees, contentStems, quantities } from '../m2/text.ts'

export { prepare, type Prepared }

/** Sentence numbers, best first: the fact's words weighted by how rare they are in the draft, plus its amounts. */
export function ranked(p: Prepared, fact: Fact): number[] {
  const stems = [...new Set(contentStems(fact.text))]
  const total = stems.reduce((s, x) => s + p.weight(x), 0) || 1
  const fq = quantities(fact.text)
  const share = (w: Prepared['windows'][number]) => {
    const amount = fq.length ? fq.filter((f) => w.qs.some((q) => agrees(f, q))).length / fq.length : 0
    // An amount of the same kind is worth showing even when it disagrees: it may contradict the fact.
    const kind = fq.length ? fq.filter((f) => f.dim !== 'count' && w.qs.some((q) => q.dim === f.dim)).length / fq.length : 0
    return stems.reduce((s, x) => s + (w.stems.has(x) ? p.weight(x) : 0), 0) / total + 0.25 * amount + 0.15 * kind
  }
  const score = new Map<number, number>()
  for (const w of p.windows) {
    // A sentence is as good as itself, or nearly as good as the pair or three it completes.
    const s = share(w) - 0.12 * (w.at.length - 1)
    for (const i of w.at) score.set(i, Math.max(score.get(i) ?? 0, w.at.length === 1 ? s : 0.9 * s))
  }
  return [...score].filter(([, s]) => s > 0.05).sort((a, b) => b[1] - a[1] || a[0] - b[0]).map(([i]) => i)
}
