// Writes the requests for a set of drafts (#206).
//   requests.ts practice|final FILE [PER] [K] [EVERY]
// EVERY = 2 takes every second keyword, to choose settings for less.
import fs from 'node:fs'
import { checkOutputPath } from '../m2/cases.ts'
import { drafts, type Part } from './cases.ts'
import { pack } from './pack.ts'

const [part, file, per = '4', k = '10', every = '1'] = process.argv.slice(2) as [Part, string, string?, string?, string?]
if (!['practice', 'final'].includes(part) || !file) throw new Error('usage: requests.ts practice|final FILE [PER] [K] [EVERY]')
const all = drafts(part)
const keywords = [...new Set(all.map((d) => d.keyword))].filter((_, i) => i % Number(every) === 0)
const out = all.filter((d) => keywords.includes(d.keyword)).flatMap((d) => pack(d, { per: Number(per), k: Number(k) }))
fs.writeFileSync(checkOutputPath(file), JSON.stringify(out))
console.log(out.length, 'requests')
