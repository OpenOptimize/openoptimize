// Every fact against its closest passages, for the local models (score.py). Holds page text,
// so it is written outside the repository. Throwaway spike code (#206).
//   passages.ts tune|held-out|final FILE
import fs from 'node:fs'
import { checkOutputPath } from '../m2/cases.ts'
import { prepare } from '../m2/lexical.ts'
import { agrees, allStems, contentStems, hasNegation, oppositeIn, quantities } from '../m2/text.ts'
import { drafts } from '../m4/cases.ts'
import { loadSet, type Half } from './cases.ts'

const [half, file] = process.argv.slice(2) as [Half | 'final', string]
if (!['tune', 'held-out', 'final'].includes(half) || !file) throw new Error('usage: passages.ts tune|held-out|final FILE')
const out = (half === 'final' ? drafts('final') : loadSet(half)).map((d) => {
  const p = prepare(d.text)
  return {
    draft: d.id,
    sentences: p.sentences,
    windows: p.windows.map((w) => ({ at: w.at, text: w.text })),
    facts: d.facts.map((f) => {
      const stems = [...new Set(contentStems(f.text))]
      const total = stems.reduce((s, x) => s + p.weight(x), 0) || 1
      const fq = quantities(f.text)
      const units = fq.filter((q) => q.dim !== 'count')
      const fall = allStems(f.text)
      const neg = hasNegation(f.text)
      return {
        id: f.id,
        text: f.text,
        hasUnits: units.length > 0,
        hasAmounts: fq.length > 0,
        /** Per window: word share, amounts with units agree, all amounts agree, an amount of the same kind disagrees, opposite word, "not" on one side only. */
        features: p.windows.map((w) => [
          stems.reduce((s, x) => s + (w.stems.has(x) ? p.weight(x) : 0), 0) / total,
          Number(units.every((q) => w.qs.some((x) => agrees(q, x)))),
          Number(fq.every((q) => w.qs.some((x) => agrees(q, x)))),
          Number(units.some((q) => w.qs.some((x) => x.dim === q.dim) && !w.qs.some((x) => agrees(q, x)))),
          Number(!!oppositeIn(fall, w.all)),
          Number(neg !== w.neg),
        ]),
      }
    }),
  }
})
fs.writeFileSync(checkOutputPath(file), JSON.stringify(out))
console.log(out.length, 'drafts', out.reduce((n, d) => n + d.facts.length, 0), 'cases')
