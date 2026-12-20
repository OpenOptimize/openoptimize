// Runs the models once over every case and saves what the decision rules need: for each
// fact, its candidate passages (the closest by words and by meaning) with their NLI
// scores. Saved by sentence number only, never page text. Throwaway spike code (#206).
import fs from 'node:fs'
import path from 'node:path'
import { sha256 } from '../pages.mjs'
import { loadDrafts, type Draft } from './cases.ts'
import { judge, LEXICAL, prepare } from './lexical.ts'
import { dot, embedder, nliScorer, spikeCache } from './models.ts'
import { agrees, allStems, contentStems, oppositeIn, quantities } from './text.ts'

export const TOP = 5

export interface Candidate {
  at: number[]
  /** Share of the fact's weighted words in the passage. */
  share: number
  /** bge cosine to the fact, query prefix on the fact. */
  sim: number
  numbersOk: boolean
  opposite: boolean
  entailment: number
  contradiction: number
}

export interface Scored {
  /** The NLI model that scored the candidates. */
  model: string
  draft: string
  /** SHA-256 of the draft text the candidates were cut from. */
  textSha: string
  set: string
  keyword: string
  kind: string
  half: string
  fact: string
  truth: string
  at: number[]
  sentences: number
  candidates: Candidate[]
}

export async function scorePairs(nliModel: string, out: string, maxWindow = 2) {
  const { drafts } = loadDrafts()
  const nli = await nliScorer(nliModel)
  const { embed } = await embedder()
  const all: Scored[] = []
  const t0 = performance.now()
  for (const d of drafts) {
    const p = prepare(d.text)
    // Passages for the models: up to two sentences, like spike 1.
    const wins = p.windows.filter((w) => w.at.length <= maxWindow)
    const wvec = await embed(wins.map((w) => w.text))
    const fvec = await embed(d.facts.map((f) => f.text), true)
    const pairs: { fi: number; wi: number }[] = []
    d.facts.forEach((f, fi) => {
      const stems = [...new Set(contentStems(f.text))]
      const total = stems.reduce((s, x) => s + p.weight(x), 0) || 1
      const share = (wi: number) => stems.reduce((s, x) => s + (wins[wi].stems.has(x) ? p.weight(x) : 0), 0) / total
      const byWords = wins.map((_, wi) => wi).sort((a, b) => share(b) - share(a) || a - b).slice(0, TOP)
      const byMeaning = wins.map((_, wi) => wi).sort((a, b) => dot(fvec[fi], wvec[b]) - dot(fvec[fi], wvec[a]) || a - b).slice(0, TOP)
      for (const wi of [...new Set([...byWords, ...byMeaning])]) pairs.push({ fi, wi })
    })
    const scores = await nli.score(pairs.map(({ fi, wi }) => ({ premise: wins[wi].text, hypothesis: d.facts[fi].text })))
    d.facts.forEach((f, fi) => {
      const stems = [...new Set(contentStems(f.text))]
      const total = stems.reduce((s, x) => s + p.weight(x), 0) || 1
      const fq = quantities(f.text).filter((q) => q.dim !== 'count')
      const fall = allStems(f.text)
      const candidates: Candidate[] = []
      pairs.forEach(({ fi: i, wi }, k) => {
        if (i !== fi) return
        const w = wins[wi]
        candidates.push({
          at: w.at,
          share: stems.reduce((s, x) => s + (w.stems.has(x) ? p.weight(x) : 0), 0) / total,
          sim: dot(fvec[fi], wvec[wi]),
          numbersOk: fq.every((q) => w.qs.some((x) => agrees(q, x))),
          opposite: !!oppositeIn(fall, w.all),
          ...scores[k],
        })
      })
      const l = d.labels[f.id]
      all.push({ model: nliModel, draft: d.id, textSha: sha256(d.text), set: d.set, keyword: d.keyword, kind: d.kind, half: d.half, fact: f.text, truth: l.label, at: l.at, sentences: p.sentences.length, candidates })
    })
    process.stderr.write('.')
  }
  const stats = nli.stats()
  process.stderr.write(`\n${nliModel}: ${stats.ran} new pairs in ${(stats.ms / 1000).toFixed(1)} s; total ${((performance.now() - t0) / 1000).toFixed(1)} s\n`)
  fs.mkdirSync(path.dirname(out), { recursive: true })
  fs.writeFileSync(out, JSON.stringify(all))
}

export type Pairs = (Scored & { hasUnits: boolean })[]
/**
 * A model's saved candidates, checked case by case against the current drafts: the model
 * that scored them, the draft, its text and the fact must all match. Labels, halves and
 * kinds come from the fixtures, not the file.
 */
export function loadPairs(model: string, drafts: Draft[], file = pairsFile(model)): Pairs | null {
  if (!fs.existsSync(file)) return null
  const list: Scored[] = JSON.parse(fs.readFileSync(file, 'utf8'))
  const order = drafts.flatMap((d) => d.facts.map((f) => ({ d, f, sha: sha256(d.text) })))
  if (list.length !== order.length) throw new Error(`${file} does not match the cases; run npm run m2:pairs -- ${model}`)
  return list.map((s, i) => {
    const { d, f, sha } = order[i]
    if (s.model !== model) throw new Error(`${file} was scored by ${s.model ?? 'an unknown model'}, not ${model}`)
    if (s.draft !== d.id || s.textSha !== sha || s.fact !== f.text) throw new Error(`${file}: case ${i} is not ${d.id} / ${f.id} as it stands; run npm run m2:pairs -- ${model}`)
    // Every case keeps its shortlist; an empty one means a damaged file, not a miss.
    if (!s.candidates?.length) throw new Error(`${file}: case ${i} (${d.id} / ${f.id}) has no candidates`)
    const l = d.labels[f.id]
    return { ...s, set: d.set, keyword: d.keyword, kind: d.kind, half: d.half, truth: l.label, at: l.at, hasUnits: quantities(f.text).some((q) => q.dim !== 'count') }
  })
}

export const pairsFile = (model: string) => path.join(spikeCache, `m2-pairs-${model.replace(/[^a-z0-9.-]+/gi, '_')}.json`)

if (import.meta.url === `file://${process.argv[1]}`) {
  const model = process.argv[2]
  if (!model) throw new Error('usage: pairs.ts <NLI model id>')
  await scorePairs(model, pairsFile(model))
}
