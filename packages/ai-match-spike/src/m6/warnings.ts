// Do the "check this" warnings point at sentences that really are wrong (#208)? Free. Worked out after the test, with no mark.
//   PAGES=... node --experimental-strip-types src/m6/warnings.ts
import fs from 'node:fs'
import path from 'node:path'
import { splitSentences } from '../m2/text.ts'
import { briefs, result, setDir } from './run.ts'

const read = (f: string) => JSON.parse(fs.readFileSync(path.join(setDir, f), 'utf8')) as Record<string, { facts: number; wrong: string[] }>
const changed = { ...read('changed-pilot.json'), ...read('changed-full.json') }
const plain = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim()
let warned = 0, right = 0, wrongLines = 0, caught = 0, stated = 0
for (const b of briefs('all')) {
  const wrong = changed[b.slug.replace(/\.txt$/, '')].wrong.flatMap(splitSentences).map(plain)
  const r = result(b, 'wrong'), lines = splitSentences(r.text).map(plain)
  const isWrong = (i: number) => wrong.some((w) => w === lines[i] || (w.length > 20 && (lines[i]?.includes(w) || w.includes(lines[i] ?? '\0'))))
  const hit = new Set<number>()
  b.points.forEach((p, i) => {
    if (r.state[i] !== 'contradicted') return
    warned++
    const at = p.facts.filter((f) => r.check.ticks[f.id].label === 'contradicted').flatMap((f) => r.check.ticks[f.id].at)
    if (at.some(isWrong)) right++
    at.filter(isWrong).forEach((k) => hit.add(k))
  })
  wrongLines += wrong.length; caught += hit.size; stated += changed[b.slug].facts
}
console.log(`wrong drafts: ${warned} warnings, ${right} point at a sentence made wrong; ${caught} of ${wrongLines} wrong sentences pointed at; ${wrongLines} of about ${stated} factual sentences were made wrong`)
for (const v of ['good', 'free', 'twice']) for (const b of briefs('all')) {
  const r = result(b, v), lines = splitSentences(r.text)
  b.points.forEach((p, i) => {
    if (r.state[i] !== 'contradicted') return
    const f = p.facts.find((x) => r.check.ticks[x.id].label === 'contradicted')!
    if (process.argv.includes('--show')) console.log(`${v} ${b.slug}: "${lines[r.check.ticks[f.id].at[0]] ?? '?'}" / AI: "${f.text}"`)
  })
}
