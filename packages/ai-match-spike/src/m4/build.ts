// Builds spike 4's final check (#206): every fact the builder kept, and pages by rank. No labels yet.
//   node --experimental-strip-types src/m4/build.ts
// Page text stays under .cache/; only its address, hash and sentence count are written. Throwaway spike code.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { pageTexts } from '../pages.mjs'
import { splitSentences } from '../m2/text.ts'

const here = path.dirname(fileURLToPath(import.meta.url))
const pkg = path.join(here, '..', '..')
const backend = path.join(pkg, '..', '..', 'backend')
const KEYWORDS = [
  'how often should you wash your hair',
  'how much water should you drink a day',
  'how to get rid of ants in the kitchen',
  'how long to boil eggs',
  'how much does a bathroom renovation cost in australia',
]
const NOT_PAGES = /(youtube|youtu\.be|facebook|instagram|tiktok|reddit|pinterest|quora|twitter|x\.com|linkedin|vimeo)\b/i
const slug = (k: string) => k.replace(/[^a-z0-9]+/g, '-')
const words = (t: string) => t.split(/\s+/).filter(Boolean).length

const raw = execFileSync('uv', ['run', '--quiet', 'python', path.join(here, '..', 'm3', 'sample.py'), '--no-web', '--pages', '--all', ...KEYWORDS], { cwd: backend, encoding: 'utf8', maxBuffer: 1 << 26, stdio: ['ignore', 'pipe', 'inherit'] })
const sampled: { keyword: string; urls: string[]; facts: { id: string }[] }[] = JSON.parse(raw)
const dir = path.join(pkg, 'set4', 'held-out')
fs.mkdirSync(dir, { recursive: true })
for (const { urls, ...s } of sampled) {
  const file = path.join(dir, `${slug(s.keyword)}.json`)
  const pages: object[] = []
  const passedOver: string[] = []
  for (const url of urls) {
    if (pages.length === 3) break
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
  const kept = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')).planted : null
  fs.writeFileSync(file, JSON.stringify({ ...s, pages, ...(passedOver.length ? { passedOver } : {}), planted: kept }, null, 1) + '\n')
  console.log(s.keyword, s.facts.length, 'facts,', pages.length, 'pages', passedOver.join('; '))
}
