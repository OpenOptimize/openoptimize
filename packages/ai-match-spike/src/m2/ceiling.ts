// The best each method family could do if its settings were tuned on the whole real set,
// check half included. Not a fair result (it has seen every answer); it shows whether
// any setting of the family could reach the bar at all. Throwaway spike code (#206).
import fs from 'node:fs'
import { loadDrafts, metrics, type Case } from './cases.ts'
import { judge, LEXICAL, prepare, type LexicalOptions } from './lexical.ts'
import { apply, NO_FLAGS, type RuleOptions } from './rules.ts'
import { quantities } from './text.ts'

const { drafts } = loadDrafts()
const real = drafts.filter((d) => d.set === 'real').map((d) => ({ d, p: prepare(d.text) }))
const fmt = (m: ReturnType<typeof metrics>) => `P ${(100 * m.precision).toFixed(0)}% R ${(100 * m.recall).toFixed(0)}%`
type Row = { cases: Case[]; label: string }
function best(rows: Row[], title: string) {
  // Highest recall with precision at least 90% on all drafts and on pages; else highest F0.5.
  const scoredRows = rows.map((r) => {
    const all = metrics(r.cases)
    const pages = metrics(r.cases.filter((c) => c.kind === 'page'))
    const f05 = (1.25 * all.precision * all.recall) / (0.25 * all.precision + all.recall)
    return { ...r, all, pages, f05, meets: all.precision >= 0.9 && pages.precision >= 0.9 }
  })
  const meeting = scoredRows.filter((r) => r.meets).sort((a, b) => Math.min(b.all.recall, b.pages.recall) - Math.min(a.all.recall, a.pages.recall))
  const top = meeting[0] ?? scoredRows.sort((a, b) => b.f05 - a.f05)[0]
  console.log(`${title}: ${meeting.length ? 'best at 90% precision' : 'never reaches 90% precision; best F0.5'}: all ${fmt(top.all)}, pages ${fmt(top.pages)} with ${top.label}`)
}

const lex: Row[] = []
for (const cover of [0.3, 0.35, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9])
  for (const coverWithNumbers of [0.2, 0.3, 0.4])
    for (const numbers of ['none', 'units', 'all'] as const)
      for (const opposites of [false, true]) {
        const o: LexicalOptions = { ...LEXICAL, cover, coverWithNumbers, numbers, opposites, polarity: true }
        const cases: Case[] = []
        for (const { d, p } of real)
          for (const f of d.facts) {
            const v = judge(p, f, o)
            cases.push({ draft: d.id, set: 'real', keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: d.labels[f.id].label, at: [], got: v.label })
          }
        lex.push({ cases, label: JSON.stringify({ cover, coverWithNumbers, numbers, opposites }) })
      }
best(lex, 'Words + amounts')

for (const file of process.argv.slice(2)) {
  const scored = JSON.parse(fs.readFileSync(file, 'utf8')).filter((s: any) => s.set === 'real').map((s: any) => ({ ...s, hasUnits: quantities(s.fact).some((q) => q.dim !== 'count') }))
  const rows: Row[] = []
  for (const entail of [0.5, 0.7, 0.8, 0.9, 0.95, 0.98, Infinity])
    for (const cover of [0.35, 0.4, 0.5, 0.6, 0.7, Infinity])
      for (const veto of [0.1, 0.3, 0.5, Infinity])
        for (const numbers of [false, true]) {
          const o: RuleOptions = { entail, cover, coverWithNumbers: 0.3, veto, numbers, opposites: true, ...NO_FLAGS }
          rows.push({ cases: apply(scored, o), label: JSON.stringify({ entail, cover, veto, numbers }) })
        }
  best(rows, `Hybrid (${file.split('/').pop()})`)
}
