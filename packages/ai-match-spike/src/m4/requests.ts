// Writes the requests for a set of drafts (#206).   requests.ts practice|final FILE [PER] [K]
import fs from 'node:fs'
import { checkOutputPath } from '../m2/cases.ts'
import { drafts, type Part } from './cases.ts'
import { pack } from './pack.ts'

const [part, file, per = '4', k = '10'] = process.argv.slice(2) as [Part, string, string?, string?]
if (!['practice', 'final'].includes(part) || !file) throw new Error('usage: requests.ts practice|final FILE [PER] [K]')
const out = drafts(part).flatMap((d) => pack(d, { per: Number(per), k: Number(k) }))
fs.writeFileSync(checkOutputPath(file), JSON.stringify(out))
console.log(out.length, 'requests')
