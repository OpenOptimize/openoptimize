// How often the sentence that decides a case is among those shown: the most any model could find (#206).
import { loadSet } from '../m3/cases.ts'
import { prepare, ranked } from './closest.ts'
const ks = [2, 3, 4, 5, 6, 8, 10, 12]
for (const half of ['tune', 'held-out'] as const)
  for (const label of ['covered', 'contradicted'] as const) {
    let n = 0
    const any = ks.map(() => 0), all = ks.map(() => 0), chars = ks.map(() => 0)
    for (const d of loadSet(half)) {
      const p = prepare(d.text)
      for (const f of d.facts) {
        const l = d.labels[f.id]
        if (l.label !== label) continue
        n++
        const r = ranked(p, f)
        ks.forEach((k, j) => {
          const top = new Set(r.slice(0, k))
          any[j] += Number(l.at.some((i) => top.has(i)))
          all[j] += Number(l.at.every((i) => top.has(i)))
          chars[j] += [...top].reduce((s, i) => s + p.sentences[i].length + 5, 0)
        })
      }
    }
    console.log(half, label, n, ks.map((k, j) => `${k}: any ${((100 * any[j]) / n).toFixed(0)} all ${((100 * all[j]) / n).toFixed(0)} chars ${(chars[j] / n).toFixed(0)}`).join(' | '))
  }
