// The score of every draft, from the true labels and from a model's ticks (#206).
//   examples.ts practice|final ANSWERS.json
import fs from 'node:fs'
import { drafts, type Part } from './cases.ts'
import type { Answer } from './score.ts'
import { score, type Score, type Ticks } from './structure.ts'

const [part, file] = process.argv.slice(2) as [Part, string]
const got = new Map<string, Ticks>()
for (const a of JSON.parse(fs.readFileSync(file, 'utf8')) as Answer[]) got.set(a.draft, { ...got.get(a.draft), ...a.labels })
const show = (s: Score) => `${String(s.total).padStart(3)} = ${s.coverage.toFixed(0)}+${s.upFront.toFixed(0)}+${s.quotable.toFixed(0)}  (covered ${s.counts.covered}/${s.counts.facts}, up front ${s.counts.upFront}/${s.counts.top}, quotable ${s.counts.quotable}/${s.counts.covered})`
let off = 0
const all = drafts(part).filter((d) => got.has(d.id))
for (const d of all) {
  const [a, b] = [score(d, d.labels), score(d, got.get(d.id)!)]
  off += Math.abs(a.total - b.total)
  console.log(`${d.id}\n  true  ${show(a)}\n  model ${show(b)}`)
}
console.log(`average gap ${(off / all.length).toFixed(1)} points over ${all.length} drafts`)
