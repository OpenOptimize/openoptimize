// The three examples, and what wrong advice does to the score (#208).
//   BLOCKS=... node --experimental-strip-types src/m5/examples.ts
// Prints fact texts and counts, never page text.
import { saved, trial, type Part, type Trial } from './drafts.ts'
import { judged } from './judged.ts'
import { DEFAULT, score } from './score.ts'

const all = trial('final'), j = judged('final'), gemini = saved('final')
const pages = all.filter((d) => d.kind === 'page').sort((a, b) => j[b.id].grade - j[a.id].grade)
const show = (d: Trial) => {
  const t = gemini[d.id], s = score(d, t)
  console.log(`\n${d.id}: grade ${j[d.id].grade}, score ${s.total}; ${Object.entries(s.groups).map(([g, x]) => `${g} ${(x * DEFAULT[g as keyof typeof DEFAULT]).toFixed(1)}/${DEFAULT[g as keyof typeof DEFAULT]}`).join(', ')}`)
  const lost = s.parts.filter((p) => p.points && p.share !== null).map((p) => {
    const group = s.parts.filter((q) => q.group === p.group && q.share !== null).reduce((n, q) => n + q.points, 0)
    return { id: p.id, lost: (1 - p.share!) * (p.points / group) * DEFAULT[p.group] }
  }).sort((a, b) => b.lost - a.lost)
  console.log('  points lost:', lost.map((l) => `${l.id} ${l.lost.toFixed(1)}`).join(', '))
  const missing = d.facts.filter((f) => t[f.id]?.label !== 'covered').sort((a, b) => d.backing[b.id] - d.backing[a.id])
  console.log(`  ticked ${d.facts.length - missing.length} of ${d.facts.length}; most repeated of the rest:`)
  for (const f of missing.slice(0, 4)) console.log(`   ${d.backing[f.id]} answers, ${t[f.id]?.label}: ${f.text}`)
}
for (const d of [pages[0], pages[7], pages[14], ...all.filter((d) => d.kind !== 'page')]) show(d)

console.log('\nwrong advice: contradicted facts by the settled labels, and how many the model also marked contradicted / covered')
for (const part of ['practice', 'final'] as Part[]) for (const kind of ['page', 'planted']) {
  const set = trial(part).filter((d) => (d.kind === 'page') === (kind === 'page')), said = saved(part)
  const wrong = set.flatMap((d) => d.facts.filter((f) => d.labels[f.id].label === 'contradicted').map((f) => said[d.id][f.id]?.label))
  const flags = set.flatMap((d) => d.facts.filter((f) => said[d.id][f.id]?.label === 'contradicted'))
  const drafts = set.filter((d) => d.facts.some((f) => said[d.id][f.id]?.label === 'contradicted')).length
  console.log(`  ${part} ${kind}: ${wrong.length} contradicted, ${wrong.filter((l) => l === 'contradicted').length} caught, ${wrong.filter((l) => l === 'covered').length} ticked as covered; ${flags.length} flags in all, on ${drafts} of ${set.length} drafts; most on one: ${Math.max(...set.map((d) => d.facts.filter((f) => said[d.id][f.id]?.label === 'contradicted').length))}, fewest ${Math.min(...set.map((d) => d.facts.filter((f) => said[d.id][f.id]?.label === 'contradicted').length))}`)
}
