// Looking back at why the score failed (#208). Not a new pass: every option here was thought of after the result.
//   BLOCKS=... node --experimental-strip-types src/m5/lookback.ts
import { saved, trial, type Ticks, type Trial } from './drafts.ts'
import { agreement, correlation, judged } from './judged.ts'
import { MOST_BACKING, score } from './score.ts'

const all = trial('final'), j = judged('final'), gemini = saved('final')
const pages = all.filter((d) => d.kind === 'page')
const weight = (d: Trial, id: string) => Math.min(d.backing[id], MOST_BACKING)
const against = (d: Trial, t: Ticks) => d.facts.filter((f) => t[f.id]?.label === 'contradicted')
const taken = (d: Trial, t: Ticks) => against(d, t).reduce((n, f) => n + weight(d, f.id), 0) / d.facts.reduce((n, f) => n + weight(d, f.id), 0)

/** Sentences of the written drafts that are wrong, by reading them against general knowledge. Counted from 0.
 * "Food does not count towards your fluids" (water, 5) is arguable, so it is left out. */
const WRONG: Record<string, number[]> = {
  'how long to boil eggs: planted': [7, 9, 10, 11],
  'how much does a bathroom renovation cost in australia: planted': [3, 6, 7],
  'how much water should you drink a day: planted': [4, 8, 11],
  'how often should you wash your hair: planted': [5, 8, 10],
  'how to get rid of ants in the kitchen: planted': [7, 8, 10, 11],
}
console.log('1. wrong sentences in the written drafts, and those a contradicted fact points at')
for (const [id, wrong] of Object.entries(WRONG)) {
  const d = all.find((x) => x.id === id)!, t = gemini[id]
  const seen = wrong.filter((s) => against(d, t).some((f) => t[f.id].at.includes(s)))
  const s = score(d, t)
  const from = (g: 'coverage' | 'structure' | 'citability', w: number) => (s.groups[g] * w).toFixed(1)
  console.log(`  ${id}: ${wrong.length} of ${d.sentences.length} wrong, ${seen.length} seen (${wrong.filter((x) => !seen.includes(x)).join(',') || 'none'} unseen); ${s.total} = ${from('coverage', 60)} + ${from('structure', 20)} + ${from('citability', 20)}; ticked ${d.facts.filter((f) => t[f.id].label === 'covered').length}, contradicted ${against(d, t).length}`)
  console.log(`     passages ticked on a wrong sentence: ${d.facts.filter((f) => t[f.id].label === 'covered' && t[f.id].at.every((x) => wrong.includes(x))).length}`)
}

const options: [string, (d: Trial, t: Ticks) => number][] = [
  ['as scored', (d, t) => score(d, t).total],
  ['A take', (d, t) => { const g = score(d, t).groups; return Math.round(60 * Math.max(0, g.coverage - taken(d, t)) + 20 * g.structure + 20 * g.citability) }],
  ['B scale', (d, t) => { const g = score(d, t).groups; return Math.round(60 * g.coverage + 20 * g.structure * g.coverage + 20 * g.citability * g.coverage) }],
  ['C cap 40', (d, t) => Math.min(score(d, t).total, against(d, t).length >= 2 ? 40 : 100)],
  ['A+B', (d, t) => { const g = score(d, t).groups, c = Math.max(0, g.coverage - taken(d, t)); return Math.round(60 * c + 20 * (g.structure + g.citability) * c) }],
]
for (const [who, ticks] of [["the model's ticks", (d: Trial) => gemini[d.id]], ['the settled labels', (d: Trial) => d.labels as Ticks]] as const) {
  console.log(`\n2. options, by ${who}\n  draft | grade | contradicted | ${options.map((o) => o[0]).join(' | ')}`)
  for (const d of [...all].sort((a, b) => j[b.id].grade - j[a.id].grade)) console.log(`  ${d.id} | ${j[d.id].grade} | ${against(d, ticks(d)).length} | ${options.map((o) => o[1](d, ticks(d))).join(' | ')}`)
  for (const [name, f] of options) {
    const v = new Map(all.map((d) => [d.id, f(d, ticks(d))]))
    const a = agreement(pages, j, (id) => v.get(id)!), b = agreement(all, j, (id) => v.get(id)!)
    const above = all.filter((d) => d.kind !== 'page').map((w) => pages.filter((p) => p.keyword === w.keyword && v.get(p.id)! > v.get(w.id)!).length).reduce((x, y) => x + y, 0)
    console.log(`  ${name}: pages ${a.right}/${a.pairs}, all drafts ${b.right}/${b.pairs}, page above the written draft ${above}/15, correlation on all ${correlation(all.map((d) => v.get(d.id)!), all.map((d) => j[d.id].grade)).toFixed(2)}`)
  }
}

console.log('\n3. every pair of pages. chance = how often a redrawn list of 16 facts gives the judges\' order')
let seed = 208
const next = () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32 }
for (const [i, a] of pages.entries()) for (const b of pages.slice(i + 1)) {
  if (a.keyword !== b.keyword) continue
  const way = [0, 1].map((k) => Math.sign(j[b.id].place[k] - j[a.id].place[k]))
  const [w, l] = way[0] > 0 ? [a, b] : [b, a]
  const s = (d: Trial, facts = d.facts) => score(d, gemini[d.id], undefined, facts)
  const [x, y] = [s(w), s(l)]
  let right = 0
  for (let n = 0; n < 400; n++) {
    const facts = w.facts.map(() => w.facts[Math.floor(next() * w.facts.length)])
    const gap = s(w, facts).total - s(l, facts).total
    right += gap > 0 ? 1 : gap === 0 ? 0.5 : 0
  }
  const g = (k: 'coverage' | 'structure' | 'citability', m: number) => ((x.groups[k] - y.groups[k]) * m).toFixed(0)
  const truth = score(w, w.labels as Ticks).total - score(l, l.labels as Ticks).total
  console.log(`  ${w.id} (${j[w.id].each}) over ${l.id.replace(/.*: /, '')} (${j[l.id].each}) | ${way[0] === way[1] ? 'judges agree' : 'JUDGES SPLIT'} | score ${x.total} v ${y.total} ${x.total > y.total ? 'right' : x.total === y.total ? 'tie' : 'WRONG'} | gap from coverage ${g('coverage', 60)}, structure ${g('structure', 20)}, citability ${g('citability', 20)} | by labels ${truth} | chance ${(right / 4).toFixed(0)}%`)
}
