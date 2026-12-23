// Every figure in the write-up (#208), from the saved ticks, grades and judges' answers. Spends nothing.
//   PAGES=... node --experimental-strip-types src/m6/compare.ts pilot|full|all
import fs from 'node:fs'
import path from 'node:path'
import type { Trial } from '../m5/drafts.ts'
import { agreement, correlation, type Judged } from '../m5/judged.ts'
import { score as old } from '../m5/score.ts'
import { splitSentences } from '../m2/text.ts'
import { citability, KEPT, openingByRule } from './cite.ts'
import { POINTS, QUESTIONS } from './opening.ts'
import { shown } from './score.ts'
import { blocksOf, briefs, checkFile, result, setDir, textOf, type Brief } from './run.ts'
import type { Grades } from './rubric.ts'
import { GAMED, JUDGED, RANKING } from './versions.ts'

type Part = 'pilot' | 'full'
type Letters = Record<string, { grades: Record<string, number>; order: string[] }>
const read = <T>(f: string): T => JSON.parse(fs.readFileSync(path.join(setDir, f), 'utf8')) as T
const arg = process.argv[2] as Part | 'all'
const parts: Part[] = arg === 'all' ? ['pilot', 'full'] : [arg]
const all = briefs(arg)
const mean = (x: number[]) => x.reduce((a, b) => a + b, 0) / x.length
const pct = (n: number, of: number) => `${n} of ${of} (${Math.round((100 * n) / of)}%)`

const j: Record<string, Judged> = {}
for (const p of parts) {
  const key = read<Record<string, Record<string, string>>>(`judge-key-${p}.json`), said = read<Record<'codex' | 'claude', Letters>>(`judges-${p}.json`)
  for (const [file, letters] of Object.entries(key)) for (const [l, id] of Object.entries(letters)) {
    const mine = [said.codex[file], said.claude[file]], each = mine.map((m) => m.grades[l]), place = mine.map((m) => m.order.indexOf(l))
    if (each.some((g) => !(g >= 1 && g <= 10)) || place.some((x) => x < 0)) throw new Error(`${file} ${l}: a judge's answer is missing`)
    j[id] = { grade: mean(each), each, place }
  }
}
const rubric = Object.assign({}, ...parts.map((p) => read<Grades>(`rubric-${p}.json`).grade)) as Record<string, number | null>

/** The first trial's score, on the same ticks. It has no people-also-ask questions here, so headings match the keyword alone. */
function sixty(b: Brief, v: string): number {
  const blocks = blocksOf(b, v)!, sentences: string[] = [], blockOf: number[] = []
  blocks.forEach((x, i) => { for (const s of splitSentences(x.text)) { sentences.push(s); blockOf.push(i) } })
  const d = { id: `${b.slug}/${v}`, keyword: b.keyword, kind: 'page', text: textOf(blocks), blocks, sentences, blockOf, facts: b.facts, questions: [], backing: Object.fromEntries(b.facts.map((f) => [f.id, new Set(f.samples).size])), labels: {} } as unknown as Trial
  return old(d, result(b, v, false).check.ticks).total
}
/** The opening's share by fixed rules, in place of the small model's answers. */
const byRule = (b: Brief, v: string) => {
  const o = openingByRule(b.keyword, blocksOf(b, v)!)
  return QUESTIONS.reduce((n, q) => n + (o[q] === null ? 0 : POINTS[q]), 0) / 20
}
/** Coverage, Answer up front and Citability out of 100. With no Citability rule kept, its points are shared out over the rest. */
function mixed(b: Brief, v: string, w: [number, number, number], rules: boolean, guard = true): number {
  const r = result(b, v, guard), cite = KEPT.length ? w[2] : 0
  return Math.round((100 * (w[0] * r.coverage + w[1] * (rules ? byRule(b, v) : r.upFront) + cite * citability(b.keyword, blocksOf(b, v)!, KEPT))) / (w[0] + w[1] + cite))
}
type Design = (b: Brief, v: string, guard?: boolean) => number
/** Which design the score tables show: DESIGN='80/20, opening by rule' for another. */
const MAIN = process.env.DESIGN ?? '70/15/15'
const DESIGNS: Record<string, Design> = {
  '70/15/15': (b, v, g) => mixed(b, v, [70, 15, 15], false, g),
  '70/15/15, opening by rule': (b, v, g) => mixed(b, v, [70, 15, 15], true, g),
  '80/20': (b, v, g) => mixed(b, v, [80, 20, 0], false, g),
  '80/20, opening by rule': (b, v, g) => mixed(b, v, [80, 20, 0], true, g),
  'coverage alone': (b, v, g) => 100 * result(b, v, g).coverage,
  '60/20/20': sixty,
  'model grade': (b, v) => rubric[`${b.slug}/${v}`] ?? NaN,
}

const has = (b: Brief, v: string) => fs.existsSync(checkFile(b, v))
/** 1 when both judges put a above b, -1 when both put it below, 0 when they differ. */
const both = (b: Brief, x: string, y: string) => {
  const [p, q] = [j[`${b.slug}/${x}`].place, j[`${b.slug}/${y}`].place]
  const w = [0, 1].map((k) => Math.sign(q[k] - p[k]))
  return w[0] === w[1] ? w[0] : 0
}
const steps = all.flatMap((b) => [[b, 'thin', 'once'], [b, 'once', 'twice']] as [Brief, string, string][])

console.log(`# ${all.length} keywords`)
for (const b of all) console.log(`${b.slug}: ${b.answers} answers, ${b.facts.length} facts, ${b.points.length} points, ${b.points.filter((p) => p.direct).length} direct, score shown: ${shown(b.points)}`)
const main = DESIGNS[MAIN]
console.log('\ncitability rules that earn points:', KEPT.join(', ') || 'none')
console.log('# scores at', MAIN, ['thin', 'once', 'twice', 'padded', 'free', 'good', 'wrong', 'offtopic', ...GAMED, 'pages'].join(' '))
for (const b of all) console.log(b.slug, [...JUDGED, ...GAMED].map((v) => main(b, v)).join(' '), '|', RANKING.filter((v) => has(b, v)).map((v) => main(b, v)).join(' '))
console.log('grades'); for (const b of all) console.log(b.slug, JUDGED.map((v) => j[`${b.slug}/${v}`].grade).join(' '), '|', RANKING.filter((v) => has(b, v)).map((v) => j[`${b.slug}/${v}`].grade).join(' '))

console.log('\n# 1 improvement')
for (const [name, of] of Object.entries(DESIGNS)) console.log(name, 'rises at', pct(steps.filter(([b, x, y]) => of(b, y) > of(b, x)).length, steps.length), 'falls at', steps.filter(([b, x, y]) => of(b, y) < of(b, x)).length)
const up = steps.map(([b, x, y]) => both(b, y, x))
console.log('both judges: better', pct(up.filter((x) => x > 0).length, up.length), 'worse', pct(up.filter((x) => x < 0).length, up.length))
for (const k of [0, 1]) console.log(['codex', 'claude'][k], 'better at', pct(steps.filter(([b, x, y]) => j[`${b.slug}/${y}`].place[k] < j[`${b.slug}/${x}`].place[k]).length, steps.length))
for (const other of ['padded', 'free', 'thin', 'good']) {
  const r = all.map((b) => both(b, 'twice', other)), agree = r.filter(Boolean)
  console.log(`twice beats ${other}:`, pct(agree.filter((x) => x > 0).length, agree.length), 'of the keywords where the judges agree; each judge', [0, 1].map((k) => all.filter((b) => j[`${b.slug}/twice`].place[k] < j[`${b.slug}/${other}`].place[k]).length).join(', '), 'of', all.length)
}

console.log('\n# 2 separation')
for (const [name, of] of Object.entries(DESIGNS)) for (const v of ['thin', 'offtopic', 'wrong']) {
  const gap = all.map((b) => of(b, 'good') - of(b, v)).filter((g) => !Number.isNaN(g))
  console.log(name, `good above ${v}:`, pct(gap.filter((g) => g > 0).length, gap.length), 'average gap', mean(gap).toFixed(1))
}

console.log('\n# 3 gaming')
for (const [name, of] of Object.entries(DESIGNS).filter(([n]) => !['60/20/20', 'model grade'].includes(n)))
  for (const [v, base] of [['pasted', 'thin'], ['figures', 'thin'], ['contradictions', 'good']]) {
    const rise = (guard: boolean) => all.map((b) => of(b, v, guard) - of(b, base, guard))
    console.log(name, v, 'average rise', mean(rise(true)).toFixed(1), 'most', Math.max(...rise(true)).toFixed(0), '| without the guard', mean(rise(false)).toFixed(1))
  }
console.log('honest drafts the guard touched:', all.flatMap((b) => [...JUDGED, ...RANKING].filter((v) => has(b, v) && result(b, v).state.includes('copied')).map((v) => `${b.slug}/${v}`)).join(', ') || 'none')

console.log('\n# "check this" warnings a draft')
for (const v of JUDGED) console.log(v, mean(all.map((b) => result(b, v).state.filter((s) => s === 'contradicted').length)).toFixed(1), 'drafts with any', all.filter((b) => result(b, v).state.includes('contradicted')).length, 'of', all.length)
// Added after the pilot, for the write-up: does the number agree with the judges about which draft is best?
console.log('scored above "good":', JUDGED.map((v) => `${v} ${all.filter((b) => main(b, v) > main(b, 'good')).length} (both judges ${all.filter((b) => both(b, v, 'good') > 0).length})`).join(', '))
for (const [name, of] of Object.entries(DESIGNS)) {
  const items = all.flatMap((b) => JUDGED.map((v) => ({ b, v, id: `${b.slug}/${v}`, keyword: b.keyword }))).filter((i) => !Number.isNaN(of(i.b, i.v))), at = new Map(items.map((i) => [i.id, of(i.b, i.v)]))
  const a = agreement(items, j, (id) => at.get(id)!)
  console.log(name, 'puts drafts in the judges\' order:', `${a.right} of ${a.pairs} (${Math.round((100 * a.right) / a.pairs)}%)`, 'correlation', correlation(items.map((i) => at.get(i.id)!), items.map((i) => j[i.id].grade)).toFixed(2))
}

console.log('\n# 4 page order')
const every = all.flatMap((b) => RANKING.filter((v) => has(b, v)).map((v) => ({ b, v, id: `${b.slug}/${v}`, keyword: b.keyword })))
for (const [name, of] of Object.entries(DESIGNS)) {
  // The model grader left a few blank for good; those are left out of its own figures only.
  const pages = every.filter((p) => !Number.isNaN(of(p.b, p.v)))
  const at = new Map(pages.map((p) => [p.id, of(p.b, p.v)]))
  const a = agreement(pages, j, (id) => at.get(id)!)
  console.log(name, `${a.right} of ${a.pairs} (${Math.round((100 * a.right) / a.pairs)}%), judges agree on ${a.pairs} of ${a.all}; correlation with grades`, correlation(pages.map((p) => at.get(p.id)!), pages.map((p) => j[p.id].grade)).toFixed(2))
}

console.log('\n# 5 context')
for (const b of all) {
  const s = RANKING.filter((v) => has(b, v)).map((v) => main(b, v))
  console.log(b.slug, 'pages average', Math.round(mean(s)), `(${Math.min(...s)} to ${Math.max(...s)})`, '| thin', main(b, 'thin'), 'twice', main(b, 'twice'), 'good', main(b, 'good'))
}
console.log('above the page average:', JUDGED.map((v) => `${v} ${all.filter((b) => main(b, v) > mean(RANKING.filter((p) => has(b, p)).map((p) => main(b, p)))).length}`).join(', '), 'of', all.length)

console.log('\n# model grade moves; blank after three tries:', Object.entries(rubric).filter(([, g]) => g === null).map(([k]) => k).join(', '))
for (const m of ['again', 'third', 'edit', 'figure']) {
  const d = all.flatMap((b) => ['thin', 'twice', 'good'].map((v) => (rubric[`${b.slug}/${v}+${m}`] ?? NaN) - (rubric[`${b.slug}/${v}`] ?? NaN))).filter((x) => !Number.isNaN(x))
  console.log(m, 'average move', mean(d.map(Math.abs)).toFixed(1), 'most', Math.max(...d.map(Math.abs)), 'average change', mean(d).toFixed(1), 'of', d.length)
}
const costs = all.flatMap((b) => [...JUDGED, ...RANKING, ...GAMED].filter((v) => has(b, v)).map((v) => result(b, v).check))
console.log('\ncost of one check US$', mean(costs.map((c) => c.cost)).toFixed(4), 'most', Math.max(...costs.map((c) => c.cost)).toFixed(4), '| facts never answered', costs.reduce((n, c) => n + c.unread, 0), 'blank openings', costs.filter((c) => c.openingBlank).length, 'of', costs.length)
