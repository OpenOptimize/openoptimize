// How much of a check is asked again after one edit (#206). A request is keyed by exactly what it sends, so only a
// request whose sentences changed is paid for again.   recheck.ts practice|final PER K
import { splitSentences } from '../m2/text.ts'
import { drafts, type Part } from './cases.ts'
import { pack, type Request } from './pack.ts'

const [part, per = '4', k = '10'] = process.argv.slice(2) as [Part, string?, string?]
const key = (r: Request) => JSON.stringify([r.system, r.chain, r.prompt])
const ADDED = 'We asked a local expert to look over this part and they were happy with it.'
const tally = { reworded: [0, 0], added: [0, 0] }
for (const d of drafts(part)) {
  const o = { per: Number(per), k: Number(k) }
  const before = new Set(pack(d, o).map(key))
  const s = splitSentences(d.text)
  // Ten edits spread evenly through the draft: a sentence reworded in place, or a new one put in.
  for (let e = 0; e < 10; e++) {
    const at = Math.floor(((e + 0.5) * s.length) / 10)
    const edits = { reworded: s.map((x, i) => (i === at ? `In short, ${x}` : x)), added: [...s.slice(0, at), ADDED, ...s.slice(at)] }
    for (const [name, lines] of Object.entries(edits) as [keyof typeof tally, string[]][]) {
      const after = pack({ ...d, text: lines.join('\n') }, o)
      tally[name][0] += after.filter((r) => !before.has(key(r))).length
      tally[name][1] += after.length
    }
  }
}
for (const [name, [again, all]] of Object.entries(tally)) console.log(`${name}: ${again} of ${all} requests asked again (${((100 * again) / all).toFixed(0)}%)`)
