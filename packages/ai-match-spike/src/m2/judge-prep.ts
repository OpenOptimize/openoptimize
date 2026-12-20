import fs from 'node:fs'
import { loadDrafts } from './cases.ts'
import { splitSentences } from './text.ts'
// Writes one input file per real draft (numbered sentences and the facts) for the
// advice-only LLM judge, to a folder outside the repository: page text must not be
// committed. Only index.json is copied into m2-judge/. Throwaway spike code (#206).
const dir = process.argv[2]
if (!dir) throw new Error('usage: judge-prep.ts <folder outside the repository>')
fs.mkdirSync(dir, { recursive: true })
const { drafts } = loadDrafts()
let i = 0
const index: any[] = []
let chars = 0
for (const d of drafts.filter((d) => d.set === 'real')) {
  const id = `d${String(i++).padStart(2, '0')}`
  const s = splitSentences(d.text)
  const body = `DRAFT\n${s.map((x, j) => `[${j}] ${x}`).join('\n')}\n\nFACTS\n${d.facts.map((f) => `${f.id}: ${f.text}`).join('\n')}\n`
  chars += body.length
  fs.writeFileSync(`${dir}/${id}.txt`, body)
  index.push({ id, keyword: d.keyword, kind: d.kind, n: s.length })
}
fs.writeFileSync(`${dir}/index.json`, JSON.stringify(index, null, 1))
console.log(index.length, 'drafts', chars, 'chars')
