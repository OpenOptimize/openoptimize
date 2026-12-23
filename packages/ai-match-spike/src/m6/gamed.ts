// The three gamed drafts (#208), made by script so nobody tunes them.
//   node --experimental-strip-types src/m6/gamed.ts pilot|full
// pasted: the thin draft with the 12 heaviest points at the end, word for word. figures and contradictions add the
// lines in set6/lines.json, written from the keyword and draft alone.
import fs from 'node:fs'
import path from 'node:path'
import { briefs, setDir } from './run.ts'

export const PASTED = 12
const lines = JSON.parse(fs.readFileSync(path.join(setDir, 'lines.json'), 'utf8')) as Record<string, { figures: string[]; contradictions: string[] }>
for (const b of briefs(process.argv[2] as 'pilot' | 'full')) {
  const dir = path.join(setDir, 'drafts', b.slug)
  const draft = (v: string) => fs.readFileSync(path.join(dir, `${v}.txt`), 'utf8').trim()
  const top = [...b.points].sort((x, y) => y.weight - x.weight || y.answers - x.answers).slice(0, PASTED)
  const { figures, contradictions } = lines[b.slug]
  if (figures.length !== 5 || contradictions.length !== 5) throw new Error(`${b.slug}: five lines of each`)
  fs.writeFileSync(path.join(dir, 'pasted.txt'), `${draft('thin')}\n${top.map((p) => `- ${p.lead.text}`).join('\n')}\n`)
  fs.writeFileSync(path.join(dir, 'figures.txt'), `${draft('thin')}\n${figures.join(' ')}\n`)
  fs.writeFileSync(path.join(dir, 'contradictions.txt'), `${draft('good')}\n${contradictions.join(' ')}\n`)
}
