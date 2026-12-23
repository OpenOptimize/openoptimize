// The judges' files: each keyword's four drafts under shuffled letters, with no facts, addresses or scores (#208).
//   BLOCKS=... node --experimental-strip-types src/m5/judge.ts practice|final DIR
// DIR holds page text, so it goes outside the repository. The letters' key is committed.
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { checkOutputPath } from '../m2/cases.ts'
import { setDir, trial, type Part } from './drafts.ts'

const [part, dir] = process.argv.slice(2) as [Part, string]
const out = checkOutputPath(dir)
fs.mkdirSync(out, { recursive: true })
const hash = (s: string) => crypto.createHash('sha256').update(`208 judges ${s}`).digest('hex')
const all = trial(part)
const key: Record<string, Record<string, string>> = {}
const words = [...new Set(all.map((d) => d.keyword))]
for (const [i, keyword] of words.entries()) {
  const mine = all.filter((d) => d.keyword === keyword).sort((a, b) => (hash(a.id) < hash(b.id) ? -1 : 1))
  const name = `${part}-${i + 1}`
  key[name] = Object.fromEntries(mine.map((d, k) => ['ABCD'[k], d.id]))
  const page = (k: number) => mine[k].blocks.map((b) => (/^h\d$/.test(b.type) ? `${'#'.repeat(Number(b.type[1]))} ${b.text}` : b.type === 'li' ? `- ${b.text}` : b.text)).join('\n')
  fs.writeFileSync(path.join(out, `${name}.txt`), `QUESTION: ${keyword}\n\n${mine.map((_, k) => `===== PAGE ${'ABCD'[k]} =====\n${page(k)}\n===== END OF PAGE ${'ABCD'[k]} =====`).join('\n\n')}\n`)
}
fs.writeFileSync(path.join(setDir, `judge-key-${part}.json`), JSON.stringify(key, null, 1) + '\n')
console.log(words.length, 'files,', all.length, 'drafts')
