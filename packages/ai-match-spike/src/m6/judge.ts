// The judges' files (#208): for each keyword one file of its drafts and one of its ranking pages, under shuffled
// letters, with no facts, tips, versions, addresses or scores.
//   PAGES=... node --experimental-strip-types src/m6/judge.ts pilot|full DIR
// DIR holds page text, so it goes outside the repository. The letters' key is committed.
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { checkOutputPath } from '../m2/cases.ts'
import { blocksOf, briefs, setDir } from './run.ts'
import { JUDGED, RANKING } from './versions.ts'

const LETTERS = 'ABCDEFGH'

const [part, dir] = process.argv.slice(2) as ['pilot' | 'full', string]
const out = checkOutputPath(dir)
fs.mkdirSync(out, { recursive: true })
const hash = (s: string) => crypto.createHash('sha256').update(`208 second judges ${s}`).digest('hex')
const key: Record<string, Record<string, string>> = {}
for (const [i, b] of briefs(part).entries())
  for (const [kind, versions] of [['drafts', JUDGED], ['pages', RANKING]] as const) {
    const mine = versions.filter((v) => blocksOf(b, v)).sort((x, y) => (hash(`${b.slug}/${x}`) < hash(`${b.slug}/${y}`) ? -1 : 1))
    if (kind === 'drafts' && mine.length !== JUDGED.length) throw new Error(`${b.slug}: only ${mine.join(', ')}`)
    const name = `${part}-${i + 1}-${kind}`
    key[name] = Object.fromEntries(mine.map((v, k) => [LETTERS[k], `${b.slug}/${v}`]))
    const text = (v: string) => blocksOf(b, v)!.map((x) => (/^h\d$/.test(x.type) ? `${'#'.repeat(Number(x.type[1]))} ${x.text}` : x.type === 'li' ? `- ${x.text}` : x.text)).join('\n')
    fs.writeFileSync(path.join(out, `${name}.txt`), `QUESTION: ${b.keyword}\n\n${mine.map((v, k) => `===== PAGE ${LETTERS[k]} =====\n${text(v)}\n===== END OF PAGE ${LETTERS[k]} =====`).join('\n\n')}\n`)
  }
fs.writeFileSync(path.join(setDir, `judge-key-${part}.json`), JSON.stringify(key, null, 1) + '\n')
console.log(Object.keys(key).length, 'files')
