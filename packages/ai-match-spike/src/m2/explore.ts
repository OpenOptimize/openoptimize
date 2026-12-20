// Scratch: run the lexical matcher over a grid on the tuning half and print the best settings.
import { loadDrafts, metrics, type Case } from './cases.ts'
import { judge, LEXICAL, prepare, type LexicalOptions } from './lexical.ts'

const { drafts } = loadDrafts()
const prepared = drafts.map((d) => ({ d, p: prepare(d.text) }))

function run(o: LexicalOptions, filter: (c: Case) => boolean): Case[] {
  const out: Case[] = []
  for (const { d, p } of prepared)
    for (const f of d.facts) {
      const v = judge(p, f, o)
      const c: Case = { draft: d.id, set: d.set, keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: d.labels[f.id].label, at: d.labels[f.id].at, got: v.label, where: v.where, why: v.why }
      if (filter(c)) out.push(c)
    }
  return out
}

const fmt = (m: ReturnType<typeof metrics>) => `P ${(100 * m.precision).toFixed(0)}% R ${(100 * m.recall).toFixed(0)}% acc ${(100 * m.accuracy).toFixed(0)}% flags ${m.flagsRight}/${m.flags}`
const rows: [number, string][] = []
for (const cover of [0.3, 0.35, 0.4, 0.45])
  for (const coverWithNumbers of [0.15, 0.2, 0.25, 0.3])
    for (const numbers of ['none', 'units', 'all'] as const)
      for (const opposites of [false, true])
        for (const polarity of [false, true]) {
          const o = { ...LEXICAL, cover, coverWithNumbers, numbers, opposites, polarity }
          const m = metrics(run(o, (c) => c.set === 'real' && c.half === 'tune'))
          const mp = metrics(run(o, (c) => c.set === 'real' && c.half === 'tune' && c.kind === 'page'))
          const f05 = (1.25 * m.precision * m.recall) / (0.25 * m.precision + m.recall)
          rows.push([f05, `${JSON.stringify({ cover, coverWithNumbers, numbers, opposites, polarity })} all: ${fmt(m)} | pages: ${fmt(mp)}`])
        }
rows.sort((a, b) => b[0] - a[0])
for (const [f, r] of rows.slice(0, 15)) console.log(f.toFixed(3), r)
