// Scratch: grid over the decision rules on the tuning half, for one saved pairs file.
import fs from 'node:fs'
import { metrics, type Case } from './cases.ts'
import { apply, NO_FLAGS, SPIKE1, type RuleOptions } from './rules.ts'
import { quantities } from './text.ts'

const scored = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')).map((s: any) => ({ ...s, hasUnits: quantities(s.fact).some((q) => q.dim !== 'count') }))
const tune = scored.filter((s: any) => s.set === 'real' && s.half === 'tune')
const fmt = (m: ReturnType<typeof metrics>) => `P ${(100 * m.precision).toFixed(0)}% R ${(100 * m.recall).toFixed(0)}% flags ${m.flagsRight}/${m.flags}`
const show = (name: string, o: RuleOptions, list = tune) => {
  const c: Case[] = apply(list, o)
  console.log(`${name}: all ${fmt(metrics(c))} | pages ${fmt(metrics(c.filter((x) => x.kind === 'page')))} | planted ${fmt(metrics(c.filter((x) => x.kind === 'planted')))}`)
}
show('spike 1 rule, wider retrieval', SPIKE1)
const rows: [number, string, RuleOptions][] = []
for (const entail of [0.5, 0.7, 0.8, 0.9, 0.95, Infinity])
  for (const cover of [0.3, 0.35, 0.4, 0.5, Infinity])
    for (const coverWithNumbers of [0.2, 0.3])
      for (const veto of [0.3, 0.5, 0.7, 0.9, Infinity])
        for (const numbers of [false, true])
          for (const opposites of [false, true]) {
            const o: RuleOptions = { entail, cover, coverWithNumbers, veto, numbers, opposites, ...NO_FLAGS }
            const c = apply(tune, o)
            const m = metrics(c)
            const mp = metrics(c.filter((x) => x.kind === 'page'))
            const f05 = (1.25 * m.precision * m.recall) / (0.25 * m.precision + m.recall)
            rows.push([f05, `all ${fmt(m)} | pages ${fmt(mp)}`, o])
          }
rows.sort((a, b) => b[0] - a[0])
for (const [f, r, o] of rows.slice(0, 12)) console.log(f.toFixed(3), r, JSON.stringify({ ...o, flag: undefined, flagSim: undefined }))
// Contradiction flags on their own, on top of the best cover rule.
const best = rows[0][2]
for (const flag of [0.5, 0.7, 0.9, 0.95])
  for (const flagSim of [0.6, 0.7, 0.8]) show(`flags ${flag} sim ${flagSim}`, { ...best, flag, flagSim })
