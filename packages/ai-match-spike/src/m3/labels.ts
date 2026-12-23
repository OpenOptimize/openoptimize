// The labelling round of the third test set (#206). Throwaway spike code.
//   labels.ts prep  tune|held-out|final DIR   one numbered file per draft, plus the rule, outside the repository
//   labels.ts check tune|held-out|final DIR   which answers in DIR/codex and DIR/claude are missing or malformed
//   labels.ts merge tune|held-out|final DIR   agreement, DIR/differ.txt to settle, and labels-HALF.json once DIR/settled.json has them all
import fs from 'node:fs'
import path from 'node:path'
import { checkOutputPath, type Draft, type Label } from '../m2/cases.ts'
import { judgeInput } from '../m2/judge-prep.ts'
import { splitSentences } from '../m2/text.ts'
import { drafts as set4, setDir as dir4 } from '../m4/cases.ts'
import { loadSet, setDir as dir3, type Half, type Labels } from './cases.ts'

const LABELS: Label[] = ['covered', 'contradicted', 'missing']
const [what, half, to] = process.argv.slice(2) as [string, Half | 'final', string]
if (!['prep', 'check', 'merge'].includes(what) || !['tune', 'held-out', 'final'].includes(half) || !to) throw new Error('usage: labels.ts prep|check|merge tune|held-out|final DIR')
// "final" is spike 4's five new keywords, labelled by the second version of the rule.
const setDir = half === 'final' ? dir4 : dir3
const dir = checkOutputPath(to)
const drafts = half === 'final' ? set4('final') : loadSet(half)
const name = (i: number) => `d${String(i).padStart(2, '0')}`

type Answer = Record<string, { label: Label; at: number[] }>
function read(who: string, i: number, d: Draft): Answer | string {
  const file = path.join(dir, who, `${name(i)}.json`)
  if (!fs.existsSync(file)) return 'no file'
  let raw: { labels: { fact: string; label: Label; at: number[] }[] }
  try {
    raw = JSON.parse(fs.readFileSync(file, 'utf8'))
  } catch {
    return 'not JSON'
  }
  const n = splitSentences(d.text).length
  const out: Answer = {}
  for (const l of raw.labels ?? []) {
    if (!LABELS.includes(l.label)) return `label "${l.label}"`
    if (!Array.isArray(l.at) || l.at.some((x) => !Number.isInteger(x) || x < 0 || x >= n)) return `${l.fact}: sentence numbers`
    if (l.label !== 'missing' && !l.at.length) return `${l.fact}: ${l.label} with no sentence`
    out[l.fact] = { label: l.label, at: l.at }
  }
  const missed = d.facts.filter((f) => !out[f.id])
  return missed.length ? `no label for ${missed.map((f) => f.id).join(', ')}` : out
}

if (what === 'prep') {
  for (const sub of ['in', 'codex', 'claude']) fs.mkdirSync(path.join(dir, sub), { recursive: true })
  fs.copyFileSync(path.join(setDir, '..', '..', '..', 'docs', 'methodology', half === 'final' ? 'ai-match-labels-2.md' : 'ai-match-labels.md'), path.join(dir, 'RULE.md'))
  drafts.forEach((d, i) => fs.writeFileSync(checkOutputPath(path.join(dir, 'in', `${name(i)}.txt`)), judgeInput(splitSentences(d.text), d.facts)))
  console.log(drafts.length, 'drafts,', drafts.reduce((n, d) => n + d.facts.length, 0), 'cases')
} else {
  let bad = 0
  const both = drafts.map((d, i) => {
    const [codex, claude] = [read('codex', i, d), read('claude', i, d)]
    for (const [who, a] of [['codex', codex], ['claude', claude]] as const) if (typeof a === 'string') bad++, console.log(name(i), who, a)
    return { d, i, codex, claude }
  })
  if (bad) process.exit(1)
  if (what === 'merge') {
    const settledFile = path.join(dir, 'settled.json')
    const settled: Record<string, { label: Label; at: number[]; why: string }> = fs.existsSync(settledFile) ? JSON.parse(fs.readFileSync(settledFile, 'utf8')) : {}
    const labels: Labels = {}
    const differ: string[] = []
    let open = 0
    const pairs: { kind: string; a: Label; b: Label }[] = []
    for (const { d, i, codex, claude } of both) {
      const s = splitSentences(d.text)
      labels[d.id] = {}
      for (const f of d.facts) {
        const [a, b] = [(codex as Answer)[f.id], (claude as Answer)[f.id]]
        pairs.push({ kind: d.kind, a: a.label, b: b.label })
        const key = `${name(i)}/${f.id}`
        if (a.label === b.label) labels[d.id][f.id] = { label: a.label, at: [...new Set([...a.at, ...b.at])].sort((x, y) => x - y), codex: a.label, claude: b.label }
        else {
          const c = settled[key]
          if (c && !LABELS.includes(c.label)) throw new Error(`${key}: ${c.label}`)
          if (c) labels[d.id][f.id] = { label: c.label, at: c.at, codex: a.label, claude: b.label, why: c.why }
          else open++
          const quote = (at: number[]) => at.map((n) => `[${n}] ${s[n]}`).join(' ')
          differ.push(`## ${key} (${d.id})\nFACT: ${f.text}\nA ${a.label}: ${quote(a.at)}\nB ${b.label}: ${quote(b.at)}\n`)
        }
      }
    }
    fs.writeFileSync(path.join(dir, 'differ.txt'), differ.join('\n'))
    for (const kind of ['page', 'planted', 'all']) {
      const p = pairs.filter((x) => kind === 'all' || x.kind === kind)
      const same = p.filter((x) => x.a === x.b).length / p.length
      const chance = LABELS.reduce((n, l) => n + (p.filter((x) => x.a === l).length * p.filter((x) => x.b === l).length) / p.length ** 2, 0)
      console.log(`${kind}: ${p.length} cases, same label ${(100 * same).toFixed(1)}%, kappa ${((same - chance) / (1 - chance)).toFixed(2)}`)
    }
    for (const a of LABELS) console.log(`codex ${a}:`, LABELS.map((b) => `claude ${b} ${pairs.filter((x) => x.a === a && x.b === b).length}`).join(', '))
    console.log(differ.length, 'differ,', open, 'not settled')
    if (!open) fs.writeFileSync(path.join(setDir, `labels-${half === 'final' ? 'held-out' : half}.json`), JSON.stringify(labels, null, 1) + '\n')
  }
}
