// Spike 3 (#206): chooses each method's setting on the tuning keywords, then checks it once.
//   compare.ts tune DIR   best setting per family by F0.5, saved to set3/settings.json
//   compare.ts test DIR   the saved settings on all four groups, with the bar
// DIR holds score.py's scores-HALF.json and combine.py's combined-HALF.json. Throwaway spike code.
import fs from 'node:fs'
import path from 'node:path'
import { metrics, passes, type Case, type Label, type Metrics } from '../m2/cases.ts'
import { loadSet, setDir, type Half, type Labels } from './cases.ts'
import { flagRows, loadScores, rows, type Row } from './methods.ts'

const [mode, dir] = process.argv.slice(2)
if (!['tune', 'test'].includes(mode) || !dir) throw new Error('usage: compare.ts tune|test DIR')
const settingsFile = path.join(setDir, 'settings.json')
const pct = (x: number) => (Number.isNaN(x) ? '–' : `${(100 * x).toFixed(0)}%`)
const f05 = (m: Metrics) => {
  const f = (1.25 * m.precision * m.recall) / (0.25 * m.precision + m.recall)
  return Number.isFinite(f) ? f : 0
}
/** Wilson 95% range for k of n. */
export function range(k: number, n: number): string {
  if (!n) return '–'
  const z = 1.96, p = k / n, d = 1 + (z * z) / n
  const mid = (p + (z * z) / (2 * n)) / d, half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d
  return `${pct(mid - half)}–${pct(mid + half)}`
}
const cell = (m: Metrics) => `${pct(m.precision)} (${m.tp}/${m.tp + m.fp}, ${range(m.tp, m.tp + m.fp)}) / ${pct(m.recall)} (${m.tp}/${m.tp + m.fn}, ${range(m.tp, m.tp + m.fn)})`

function load(half: Half) {
  const drafts = loadSet(half)
  for (const d of drafts) for (const f of d.facts) if (!d.labels[f.id]) throw new Error(`${d.id}: ${f.id} has no label`)
  const mix = path.join(dir, `combined-${half}.json`)
  return { drafts, scored: loadScores(path.join(dir, `scores-${half}.json`), drafts), combined: fs.existsSync(mix) ? (JSON.parse(fs.readFileSync(mix, 'utf8')) as number[]) : null }
}
const pagesOf = (c: Case[]) => c.filter((x) => x.kind === 'page')

if (mode === 'tune') {
  const { drafts, scored, combined } = load('tune')
  const best = new Map<string, { row: Row; f: number; n: number; clears: number }>()
  for (const row of rows(drafts, scored, combined)) {
    const f = f05(metrics(row.cases))
    const now = best.get(row.family)
    const clears = Number(passes(metrics(row.cases)) && passes(metrics(pagesOf(row.cases))))
    if (!now) best.set(row.family, { row, f, n: 1, clears })
    else best.set(row.family, { ...(f > now.f ? { row, f } : now), n: now.n + 1, clears: now.clears + clears })
  }
  const settings: Record<string, string> = {}
  console.log('| method | settings tried | cleared both tuning groups | chosen | F0.5 | all | pages |\n|---|---|---|---|---|---|---|')
  for (const [family, { row, f, n, clears }] of [...best].sort((a, b) => parseInt(a[0]) - parseInt(b[0]))) {
    settings[family] = row.setting
    console.log(`| ${family} | ${n} | ${clears} | \`${row.setting}\` | ${f.toFixed(3)} | ${cell(metrics(row.cases))} | ${cell(metrics(pagesOf(row.cases)))} |`)
  }
  // Flags: at least 80% right on both tuning groups, then the most right; otherwise none are raised.
  let flag: { row: Row; right: number } | null = null
  let top: { row: Row; m: Metrics } | null = null
  for (const row of flagRows(drafts, scored)) {
    const [m, p] = [metrics(row.cases), metrics(pagesOf(row.cases))]
    if (m.flags >= 5 && (!top || m.flagsRight / m.flags > top.m.flagsRight / top.m.flags)) top = { row, m }
    if (m.flags && m.flagsRight / m.flags >= 0.8 && (!p.flags || p.flagsRight / p.flags >= 0.8) && m.flagsRight > (flag?.right ?? 0)) flag = { row, right: m.flagsRight }
  }
  if (flag) settings['Contradiction flags'] = flag.row.setting
  const shown = flag?.row ?? top?.row
  if (shown) {
    const [m, p] = [metrics(shown.cases), metrics(pagesOf(shown.cases))]
    console.log(`\nContradiction flags: ${flag ? 'chosen' : 'none reaches 80% on both groups; the closest was'} \`${shown.setting}\`, right ${m.flagsRight}/${m.flags} of ${m.contradictions} (pages ${p.flagsRight}/${p.flags} of ${p.contradictions})`)
  }
  fs.writeFileSync(settingsFile, JSON.stringify(settings, null, 1) + '\n')
} else {
  const settings: Record<string, string> = JSON.parse(fs.readFileSync(settingsFile, 'utf8'))
  const got = new Map<string, Partial<Record<Half, Case[]>>>()
  for (const half of ['tune', 'held-out'] as const) {
    const { drafts, scored, combined } = load(half)
    for (const gen of [rows(drafts, scored, combined), flagRows(drafts, scored)])
      for (const row of gen) if (settings[row.family] === row.setting) got.set(row.family, { ...got.get(row.family), [half]: row.cases })
    const labels: Labels = JSON.parse(fs.readFileSync(path.join(setDir, `labels-${half}.json`), 'utf8'))
    type Answers = Record<string, Record<string, Label>>
    const judge = (name: string, answers: Answers, truth: (d: string, f: string) => Label) => {
      const cases: Case[] = drafts.flatMap((d) => d.facts.map((f) => ({ draft: d.id, set: 'real', keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: truth(d.id, f.id), at: [], got: answers[d.id][f.id] })))
      got.set(name, { ...got.get(name), [half]: cases })
    }
    const read = <T>(name: string): T => JSON.parse(fs.readFileSync(path.join(setDir, `${name}-${half}.json`), 'utf8')) as T
    const settled = (d: string, f: string) => labels[d][f].label
    judge('7. Language-model judge (Claude Sonnet, advice only)', read<Answers>('judge'), settled)
    judge('7b. The same, against the Codex labels alone', read<Answers>('judge'), (d, f) => labels[d][f].codex)
    judge('15. Open language model on this server (Qwen 3.5 9B)', read<{ answers: Answers }>('judge-local9').answers, settled)
    judge('16. Open language model on this server (Qwen 3.5 27B)', read<{ answers: Answers }>('judge-local27').answers, settled)
  }
  console.log('Covered: precision / recall.\n\n| method | tuning, all | tuning, pages | held-out, all | held-out, pages | passes |\n|---|---|---|---|---|---|')
  const groups = (g: Partial<Record<Half, Case[]>>) => [g.tune!, pagesOf(g.tune!), g['held-out']!, pagesOf(g['held-out']!)].map(metrics)
  for (const [family, g] of [...got].sort((a, b) => parseInt(a[0]) - parseInt(b[0]))) {
    if (family === 'Contradiction flags') continue
    const ms = groups(g)
    console.log(`| ${family} | ${ms.map(cell).join(' | ')} | ${ms.every(passes) ? 'yes' : 'no'} |`)
  }
  // The same again on only the cases both labellers called alike from the start (#206: close calls set aside).
  const alike = (half: Half) => {
    const labels: Labels = JSON.parse(fs.readFileSync(path.join(setDir, `labels-${half}.json`), 'utf8'))
    return loadSet(half).flatMap((d) => d.facts.map((f) => labels[d.id][f.id].codex === labels[d.id][f.id].claude))
  }
  const mask = { tune: alike('tune'), 'held-out': alike('held-out') }
  console.log('\nCovered, only where both labellers agreed.\n\n| method | tuning, all | tuning, pages | held-out, all | held-out, pages |\n|---|---|---|---|---|')
  for (const [family, g] of [...got].sort((a, b) => parseInt(a[0]) - parseInt(b[0]))) {
    if (family === 'Contradiction flags') continue
    const ms = groups({ tune: g.tune!.filter((_, i) => mask.tune[i]), 'held-out': g['held-out']!.filter((_, i) => mask['held-out'][i]) })
    console.log(`| ${family} | ${ms.map((m) => `${pct(m.precision)} / ${pct(m.recall)}`).join(' | ')} |`)
  }
  console.log('\nContradiction flags, right / raised (contradictions in the group).\n')
  for (const [family, g] of got) {
    const ms = groups(g)
    if (ms.some((m) => m.flags)) console.log(`- ${family}: ${ms.map((m) => `${m.flagsRight}/${m.flags} (${m.contradictions})`).join(', ')}`)
  }
}
