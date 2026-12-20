// Scratch: list the lexical matcher's mistakes on the tuning half for one setting.
import { loadDrafts } from './cases.ts'
import { judge, LEXICAL, prepare } from './lexical.ts'
const o = { ...LEXICAL, ...JSON.parse(process.argv[2] ?? '{}') }
const { drafts } = loadDrafts()
for (const d of drafts) {
  if (d.set !== 'real' || d.half !== (process.argv[3] ?? 'tune')) continue
  const p = prepare(d.text)
  for (const f of d.facts) {
    const v = judge(p, f, o)
    const t = d.labels[f.id]
    const gotC = v.label === 'covered', isC = t.label === 'covered'
    if (gotC === isC) continue
    console.log(`\n[${d.keyword.slice(0, 22)}/${d.kind}] ${t.label} -> ${v.label} (${v.why}) FACT: ${f.text}`)
    console.log(`   got@${v.where?.join(',')}: ${v.where ? v.where.map((j) => p.sentences[j]).join(' | ').slice(0, 220) : ''}`)
    if (t.at.length) console.log(`   label@${t.at.join(',')}: ${t.at.map((j) => p.sentences[j]).join(' | ').slice(0, 260)}`)
  }
}
