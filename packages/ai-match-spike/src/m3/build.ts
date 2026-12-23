// Builds the third test set (#206): facts from the builder, pages by rank, no labels yet.
//   node --experimental-strip-types src/m3/build.ts tune|held-out
// The tuning half keeps #230's pages and planted drafts. Page text stays under .cache/; only
// its address, hash and sentence count are written. Throwaway spike code.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { pageTexts } from '../pages.mjs'
import { splitSentences } from '../m2/text.ts'

const here = path.dirname(fileURLToPath(import.meta.url))
const pkg = path.join(here, '..', '..')
const backend = path.join(pkg, '..', '..', 'backend')
export const HELD_OUT = [
  'how often should you replace a mattress',
  'how long does cooked chicken last in the fridge',
  'how much protein do i need to build muscle',
  'how to remove rust from tools',
  'when to prune roses in australia',
  'how much does it cost to install solar panels in australia',
  'how often should you service your car',
]
const NOT_PAGES = /(youtube|youtu\.be|facebook|instagram|tiktok|reddit|pinterest|quora|twitter|x\.com|linkedin|vimeo)\b/i
const slug = (k: string) => k.replace(/[^a-z0-9]+/g, '-')
const words = (t: string) => t.split(/\s+/).filter(Boolean).length

const half = process.argv[2]
if (half !== 'tune' && half !== 'held-out') throw new Error('usage: build.ts tune|held-out')
const old = fs.readdirSync(path.join(pkg, 'real')).sort().map((f) => JSON.parse(fs.readFileSync(path.join(pkg, 'real', f), 'utf8')))
const keywords: string[] = half === 'tune' ? old.map((o) => o.keyword) : HELD_OUT
const raw = execFileSync('uv', ['run', '--quiet', 'python', path.join(here, 'sample.py'), half === 'tune' ? '--no-web' : '--pages', ...keywords], { cwd: backend, encoding: 'utf8', maxBuffer: 1 << 26, stdio: ['ignore', 'pipe', 'inherit'] })
const sampled: { keyword: string; urls: string[]; facts: { id: string }[] }[] = JSON.parse(raw)
const dir = path.join(pkg, 'set3', half)
fs.mkdirSync(dir, { recursive: true })
for (const { urls, ...s } of sampled) {
  const before = old.find((o) => o.keyword === s.keyword)
  const file = path.join(dir, `${slug(s.keyword)}.json`)
  const pages: object[] = []
  const passedOver: string[] = []
  for (const url of before ? before.pages.map((p: { url: string }) => p.url) : urls) {
    if (pages.length === (before ? 2 : 3)) break
    const host = new URL(url).hostname
    if (NOT_PAGES.test(host)) continue
    const pin = pageTexts([url])[url]
    const n = words(pin.text ?? '')
    if (n < 200 || n > 3500) {
      passedOver.push(`${host}: ${pin.text ? `${n} words` : 'could not be read'}`)
      continue
    }
    pages.push({ url, fetched: pin.fetched, sha256: pin.sha256, words: n, sentences: splitSentences(pin.text).length })
  }
  const kept = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')).planted : undefined
  fs.writeFileSync(file, JSON.stringify({ ...s, pages, ...(passedOver.length ? { passedOver } : {}), planted: before?.planted.text ?? kept ?? null }, null, 1) + '\n')
  console.log(s.keyword, (s as unknown as { factsKept: number }).factsKept, 'facts kept,', s.facts.length, 'used,', pages.length, 'pages', passedOver.join('; '))
}
