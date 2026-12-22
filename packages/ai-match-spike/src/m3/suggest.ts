// What each method's "covered" answers would be like as suggestions, on the held-out drafts (#206).
//   suggest.ts DIR [SECOND]   DIR as for compare.ts; SECOND is the labelling folder with settled.json's keys and second.json
// With SECOND, also: the bar again with the other model's settling of the close calls. Throwaway spike code.
import fs from 'node:fs'
import path from 'node:path'
import { metrics, type Case, type Label } from '../m2/cases.ts'
import { loadSet, setDir, type Labels } from './cases.ts'
import { loadScores, rows } from './methods.ts'

const [dir, second] = process.argv.slice(2)
if (!dir) throw new Error('usage: suggest.ts DIR [SECOND]')
const read = <T>(f: string): T => JSON.parse(fs.readFileSync(f, 'utf8')) as T
type Answers = Record<string, Record<string, Label>>
const settings = read<Record<string, string>>(path.join(setDir, 'settings.json'))
const labels = read<Labels>(path.join(setDir, 'labels-held-out.json'))
const drafts = loadSet('held-out')
const got = new Map<string, Case[]>()
for (const row of rows(drafts, loadScores(path.join(dir, 'scores-held-out.json'), drafts), read<number[]>(path.join(dir, 'combined-held-out.json'))))
  if (settings[row.family] === row.setting) got.set(row.family, row.cases)
const judge = (name: string, a: Answers) =>
  got.set(name, drafts.flatMap((d) => d.facts.map((f) => ({ draft: d.id, set: 'real' as const, keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: labels[d.id][f.id].label, at: [], got: a[d.id][f.id] }))))
judge('7. Claude Sonnet', read<Answers>(path.join(setDir, 'judge-held-out.json')))
judge('15. Qwen 3.5 9B', read<{ answers: Answers }>(path.join(setDir, 'judge-local9-held-out.json')).answers)
judge('16. Qwen 3.5 27B', read<{ answers: Answers }>(path.join(setDir, 'judge-local27-held-out.json')).answers)

const pages = (c: Case[]) => c.filter((x) => x.kind === 'page')
console.log('| method | suggestions per page | wrong per page | wrong ones that the page contradicts | pages with none wrong | coverage off by, average (worst) |\n|---|---|---|---|---|---|')
for (const [name, cases] of [...got].sort((a, b) => parseInt(a[0]) - parseInt(b[0]))) {
  const by = Map.groupBy(pages(cases), (c) => c.draft)
  const said = pages(cases).filter((c) => c.got === 'covered')
  const wrong = said.filter((c) => c.truth !== 'covered')
  const off = [...by.values()].map((c) => (100 * Math.abs(c.filter((x) => x.got === 'covered').length - c.filter((x) => x.truth === 'covered').length)) / c.length)
  const clean = [...by.values()].filter((c) => !c.some((x) => x.got === 'covered' && x.truth !== 'covered')).length
  console.log(`| ${name} | ${(said.length / by.size).toFixed(1)} | ${(wrong.length / by.size).toFixed(1)} | ${wrong.filter((c) => c.truth === 'contradicted').length} of ${wrong.length} | ${clean} of ${by.size} | ${(off.reduce((a, b) => a + b, 0) / off.length).toFixed(0)} points (${Math.max(...off).toFixed(0)}) |`)
}
if (second) {
  const other = new Map(read<{ labels: { fact: string; label: Label }[] }>(path.join(second, 'second.json')).labels.map((l) => [l.fact, l.label]))
  const key = new Map(drafts.flatMap((d, i) => d.facts.map((f) => [`${d.id}\n${f.text}`, `d${String(i).padStart(2, '0')}/${f.id}`] as const)))
  console.log('\nWith the other model settling the close calls: precision / recall, all; pages\n')
  for (const [name, cases] of [...got].sort((a, b) => parseInt(a[0]) - parseInt(b[0]))) {
    const c = cases.map((x) => ({ ...x, truth: other.get(key.get(`${x.draft}\n${x.fact}`)!) ?? x.truth }))
    console.log(`- ${name}: ${[metrics(c), metrics(pages(c))].map((m) => `${(100 * m.precision).toFixed(0)}% / ${(100 * m.recall).toFixed(0)}%`).join('; ')}`)
  }
}
