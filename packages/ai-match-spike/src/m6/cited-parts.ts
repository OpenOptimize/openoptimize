// Every Citability, Structure and opening part for each ranking page (#208), for cited.stats.py.
//   CITED=PAGES WORK=... node --experimental-strip-types src/m6/cited-parts.ts     # asks the small model about each opening
import fs from 'node:fs'
import path from 'node:path'
import type { Block } from '../../../scorer/src/types.ts'
import { openingByRule, parts } from './cite.ts'
import { opening, openingAsk, POINTS, QUESTIONS, readOpening, type Asked } from './opening.ts'
import { ask, setDir } from './run.ts'

interface Row { keyword: string; rank: number; url: string; by: Record<string, number>; words?: number }
const rows = (JSON.parse(fs.readFileSync(path.join(setDir, 'cited.json'), 'utf8')) as Row[]).filter((r) => r.words)
const pages = JSON.parse(fs.readFileSync(process.env.CITED ?? '', 'utf8')) as Record<string, Block[]>
const said: (Record<Asked, number | null> | null)[] = rows.map(() => null)
for (let round = 1; round <= 3; round++) {
  const left = rows.map((_, i) => i).filter((i) => !said[i])
  const got = ask(left.map((i) => openingAsk(rows[i].keyword, pages[rows[i].url], round)), process.env.WORK ?? '')
  left.forEach((i, k) => { said[i] = readOpening(got[k].text, opening(pages[rows[i].url]).length) })
}
const yes = (o: Record<Asked, number | null> | null, who: string) => {
  const out = Object.fromEntries(QUESTIONS.map((q) => [`${who}_${q}`, Number((o?.[q] ?? null) !== null)]))
  return { ...out, [`${who}_opening`]: QUESTIONS.reduce((n, q) => n + out[`${who}_${q}`] * POINTS[q], 0) / 20 }
}
const out = rows.map((r, i) => ({
  keyword: r.keyword, rank: r.rank, words: r.words, by: r.by,
  ...parts(r.keyword, pages[r.url]), ...yes(said[i], 'model'), ...yes(openingByRule(r.keyword, pages[r.url]), 'rule'),
}))
fs.writeFileSync(path.join(setDir, 'cited-parts.json'), JSON.stringify(out.map((o) => ({ ...o })), null, 0).replace(/\},\{/g, '},\n{') + '\n')
console.log(rows.length, 'pages,', said.filter((s) => !s).length, 'openings left blank')
