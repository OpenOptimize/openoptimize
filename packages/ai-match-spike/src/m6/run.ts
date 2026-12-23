// Runs the test's checks (#208). Drafts are in set6/drafts/KEYWORD/VERSION.txt; ranking pages are read from PAGES.
//   source keys, then: PAGES=... WORK=... node --experimental-strip-types src/m6/run.ts check|tips VERSION... [--part pilot|full]
// check asks the model for ticks and the opening, and saves labels and line numbers in set6/checks. tips prints to WORK.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { Block } from '../../../scorer/src/types.ts'
import type { Draft } from '../m2/cases.ts'
import { pack, type Request } from '../m4/pack.ts'
import { points, type Listed, type Point } from './facts.ts'
import { opening, openingAsk, readOpening, type Ask, type Asked } from './opening.ts'
import { score, states, type Tick } from './score.ts'
import { tips } from './tips.ts'

export const setDir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'set6')
const read = <T>(f: string): T => JSON.parse(fs.readFileSync(f, 'utf8')) as T
export interface Page { rank: number; url: string; sha256: string; words: number }
export interface Brief { keyword: string; slug: string; answers: number; facts: Listed[]; points: Point[]; pages: Page[] }
export interface Check { ticks: Record<string, Tick>; opening: Record<Asked, number | null>; cost: number; unread: number; openingBlank: boolean }

export const slugOf = (k: string) => k.replace(/[^a-z0-9]+/g, '-')
export function briefs(part: 'pilot' | 'full' | 'all'): Brief[] {
  const k = read<Record<'pilot' | 'full', string[]>>(path.join(setDir, 'keywords.json'))
  return (part === 'all' ? [...k.pilot, ...k.full] : k[part]).map((keyword) => {
    const slug = slugOf(keyword)
    const b = read<{ answers: number; facts: Listed[]; pages: Page[] }>(path.join(setDir, 'facts', `${slug}.json`))
    return { ...b, keyword, slug, points: points(keyword, b.facts, b.answers) }
  })
}

export function parse(text: string): Block[] {
  return text.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
    const h = l.match(/^(#{1,3})\s+(.*)$/)
    if (h) return { type: `h${h[1].length}` as Block['type'], text: h[2] }
    const li = l.match(/^(?:[-*•]|\d+\.)\s+(.*)$/)
    return li ? { type: 'li' as const, text: li[1] } : { type: 'p' as const, text: l }
  })
}
let texts: Record<string, Block[]> | undefined
/** A version is a draft's file name, or page-1 to page-5. */
export function blocksOf(b: Brief, version: string): Block[] | null {
  const n = version.match(/^page-(\d)$/)
  if (n) {
    texts ??= read<Record<string, Block[]>>(process.env.PAGES ?? '')
    return b.pages[Number(n[1]) - 1] ? texts[b.pages[Number(n[1]) - 1].url] : null
  }
  const f = path.join(setDir, 'drafts', b.slug, `${version}.txt`)
  return fs.existsSync(f) ? parse(fs.readFileSync(f, 'utf8')) : null
}
export const textOf = (blocks: Block[]) => blocks.map((x) => x.text).join('\n')
export const checkFile = (b: Brief, version: string) => path.join(setDir, 'checks', b.slug, `${version}.json`)
export const checkOf = (b: Brief, version: string) => read<Check>(checkFile(b, version))

export function ask(todo: Ask[], work: string): { text: string; error: string | null; cost: number }[] {
  if (!todo.length) return []
  const at = path.join(work, `ask-${process.pid}`)
  fs.writeFileSync(`${at}.json`, JSON.stringify(todo))
  const here = path.dirname(fileURLToPath(import.meta.url))
  console.log(execFileSync('uv', ['run', '--quiet', 'python', path.join(here, 'model.py'), `${at}.json`, `${at}-out.json`], { cwd: path.join(here, '../../../../backend'), encoding: 'utf8' }).trim())
  return read(`${at}-out.json`)
}

const LABEL = { C: 'covered', X: 'contradicted', M: 'missing' } as const
/** Each fact's answer, or null when the model left it out. The same reading as src/m4/ask.py. */
function readTicks(text: string, r: Request): (Tick | null)[] {
  const out: (Tick | null)[] = r.facts.map(() => null)
  for (const m of text.matchAll(/^\W*([A-Z])\W+([CXM])\b[^\d\n]*([\d,\s and–-]*)/gm)) {
    const i = m[1].charCodeAt(0) - 65
    if (i >= out.length || out[i]) continue
    const at: number[] = []
    for (const [, a, z] of m[3].matchAll(/(\d+)(?:\s*[–-]\s*(\d+))?/g))
      for (let n = Number(a); n <= Math.min(Number(z ?? a), r.shown.length); n++) if (n > 0 && !at.includes(r.shown[n - 1])) at.push(r.shown[n - 1])
    out[i] = { label: LABEL[m[2] as keyof typeof LABEL], at }
  }
  return out
}

function check(all: Brief[], versions: string[], work: string): void {
  const jobs = all.flatMap((b) => versions.flatMap((v) => {
    const blocks = blocksOf(b, v)
    return blocks && !fs.existsSync(checkFile(b, v)) ? [{ b, v, blocks, id: `${b.slug}/${v}` }] : []
  }))
  const saved = new Map(jobs.map((j) => [j.id, { ticks: {}, opening: { answer: null, specific: null, start: null }, cost: 0, unread: 0, openingBlank: true } as Check]))
  const draft = (j: (typeof jobs)[number], facts: Listed[]) => ({ id: j.id, keyword: j.b.keyword, kind: 'page', text: textOf(j.blocks), facts, labels: {} }) as unknown as Draft
  // First every fact, a few at a time; then those left out, one at a time, up to twice.
  for (let round = 1; round <= 3; round++) {
    const requests = jobs.flatMap((j) => {
      const left = j.b.facts.filter((f) => !saved.get(j.id)!.ticks[f.id])
      return round === 1 ? pack(draft(j, left), { per: 4, k: 10 }) : left.flatMap((f) => pack(draft(j, [f]), { per: 4, k: 10 }))
    })
    const opens = jobs.filter((j) => saved.get(j.id)!.openingBlank)
    const got = ask([...requests.map((r) => ({ system: r.system, chain: r.chain, prompt: r.prompt, what: 'ticks', n: round })), ...opens.map((j) => openingAsk(j.b.keyword, j.blocks, round))], work)
    requests.forEach((r, i) => {
      const s = saved.get(r.draft)!
      s.cost += got[i].cost
      readTicks(got[i].text, r).forEach((t, k) => { if (t) s.ticks[r.facts[k]] = t })
    })
    opens.forEach((j, i) => {
      const s = saved.get(j.id)!, g = got[requests.length + i], a = readOpening(g.text, opening(j.blocks).length)
      s.cost += g.cost
      if (a) Object.assign(s, { opening: a, openingBlank: false })
    })
  }
  for (const j of jobs) {
    const s = saved.get(j.id)!
    for (const f of j.b.facts) if (!s.ticks[f.id]) { s.ticks[f.id] = { label: 'missing', at: [] }; s.unread++ }
    fs.mkdirSync(path.dirname(checkFile(j.b, j.v)), { recursive: true })
    fs.writeFileSync(checkFile(j.b, j.v), JSON.stringify({ ...s, cost: Number(s.cost.toFixed(6)) }) + '\n')
  }
  console.log(jobs.length, 'drafts checked, US$', [...saved.values()].reduce((n, s) => n + s.cost, 0).toFixed(3), 'unread', [...saved.values()].reduce((n, s) => n + s.unread, 0), 'blank openings', [...saved.values()].filter((s) => s.openingBlank).length)
}

export function result(b: Brief, version: string, guard = true) {
  const c = checkOf(b, version), text = textOf(blocksOf(b, version)!)
  const state = states(text, b.points, c.ticks, guard)
  return { state, check: c, text, ...score(b.points, state, c.opening) }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2), at = args.indexOf('--part')
  const part = (at < 0 ? 'pilot' : args.splice(at, 2)[1]) as 'pilot' | 'full'
  const [what, ...versions] = args, all = briefs(part), work = process.env.WORK ?? ''
  if (what === 'check') check(all, versions, work)
  else if (what === 'tips') for (const b of all) for (const v of versions) {
    const r = result(b, v)
    const dir = path.join(work, `tips-${v}`)
    fs.mkdirSync(dir, { recursive: true })
    fs.writeFileSync(path.join(dir, `${b.slug}.txt`), tips(r.text, b.points, r.state, r.check.ticks, r.check.opening).map((t, i) => `${i + 1}. ${t}`).join('\n') + '\n')
  }
  else throw new Error('check or tips')
}
