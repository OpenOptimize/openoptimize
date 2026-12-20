// Local models for spike 2 (#206), run with transformers.js in Node, full precision.
// Scores are cached by model and pair hash under the git-ignored .cache/, so tuning a
// rule never runs a model twice. Throwaway spike code.
import { AutoModelForSequenceClassification, AutoTokenizer, env, pipeline, type FeatureExtractionPipeline, type PreTrainedModel, type PreTrainedTokenizer } from '@huggingface/transformers'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { safeCacheDir } from '../pages.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../..')
env.cacheDir = path.join(root, '.cache', 'models')
const cacheDir = path.resolve(process.env.OPENOPTIMIZE_CACHE_DIR ?? path.join(root, '.cache'))
if (!safeCacheDir(cacheDir)) throw new Error(`OPENOPTIMIZE_CACHE_DIR (${cacheDir}) is inside the repository but not under .cache/`)
export const spikeCache = path.join(cacheDir, 'ai-match-spike')
const scoreDir = path.join(spikeCache, 'm2-scores')

export interface Nli {
  entailment: number
  contradiction: number
}

const hash = (s: string) => crypto.createHash('sha256').update(s, 'utf8').digest('hex').slice(0, 32)

/** Scores are stored by hash only: no page text leaves the pinned cache. */
function store(name: string) {
  const file = path.join(scoreDir, `${name.replace(/[^a-z0-9.-]+/gi, '_')}.json`)
  const map: Record<string, number[]> = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : {}
  return {
    map,
    save() {
      fs.mkdirSync(scoreDir, { recursive: true })
      fs.writeFileSync(file, JSON.stringify(map))
    },
  }
}

export async function nliScorer(modelId: string, batchSize = Number(process.env.BATCH ?? 8)) {
  const s = store(`nli-${modelId}`)
  let loaded: { model: PreTrainedModel; tokenizer: PreTrainedTokenizer; id2label: Record<string, string> } | null = null
  const load = async () => {
    const tokenizer = await AutoTokenizer.from_pretrained(modelId)
    const model = await AutoModelForSequenceClassification.from_pretrained(modelId, { dtype: 'fp32', device: 'cpu' })
    // Classification models carry their label names in the config; the type does not say so.
    const id2label = (model.config as unknown as { id2label: Record<string, string> }).id2label
    return { model, tokenizer, id2label }
  }
  let ms = 0
  let ran = 0
  /** premise = draft passage, hypothesis = fact. */
  async function score(pairs: { premise: string; hypothesis: string }[]): Promise<Nli[]> {
    const keys = pairs.map((p) => hash(`${p.premise}\u0000${p.hypothesis}`))
    const todo = [...new Set(keys.map((k, i) => (s.map[k] ? -1 : i)).filter((i) => i >= 0).map((i) => keys[i]))].map((k) => keys.indexOf(k))
    if (todo.length) {
      loaded ??= await load()
      const { model, tokenizer, id2label } = loaded
      // Similar lengths together, so a batch pads to its longest pair and no further.
      todo.sort((a, b) => pairs[a].premise.length - pairs[b].premise.length)
      const t0 = performance.now()
      for (let i = 0; i < todo.length; i += batchSize) {
        const batch = todo.slice(i, i + batchSize)
        const inputs = tokenizer(batch.map((j) => pairs[j].premise), { text_pair: batch.map((j) => pairs[j].hypothesis), padding: true, truncation: true, max_length: 512 })
        const { logits } = await model(inputs)
        const [n, k] = logits.dims
        for (let r = 0; r < n; r++) {
          const row = Array.from(logits.data.slice(r * k, (r + 1) * k) as Float32Array)
          const max = Math.max(...row)
          const exp = row.map((x) => Math.exp(x - max))
          const sum = exp.reduce((a, b) => a + b, 0)
          const p = Object.fromEntries(row.map((_, c) => [String(id2label[c]).toLowerCase(), exp[c] / sum]))
          s.map[keys[batch[r]]] = [p.entailment ?? 0, p.contradiction ?? 0]
        }
      }
      ms += performance.now() - t0
      ran += todo.length
      s.save()
    }
    return keys.map((k) => ({ entailment: s.map[k][0], contradiction: s.map[k][1] }))
  }
  return { score, stats: () => ({ ms, ran }) }
}

const BGE_QUERY = 'Represent this sentence for searching relevant passages: '

export async function embedder(modelId = 'Xenova/bge-small-en-v1.5') {
  let pipe: FeatureExtractionPipeline | null = null
  async function embed(texts: string[], query = false): Promise<Float32Array[]> {
    pipe ??= await pipeline('feature-extraction', modelId, { dtype: 'fp32', device: 'cpu' })
    const out: Float32Array[] = []
    for (let i = 0; i < texts.length; i += 32) {
      const t = await pipe(texts.slice(i, i + 32).map((x) => (query ? BGE_QUERY + x : x)), { pooling: 'cls', normalize: true })
      const [n, d] = t.dims
      for (let r = 0; r < n; r++) out.push(t.data.slice(r * d, (r + 1) * d) as Float32Array)
    }
    return out
  }
  return { embed }
}

export const dot = (a: Float32Array, b: Float32Array) => {
  let s = 0
  for (let i = 0; i < a.length; i++) s += a[i] * b[i]
  return s
}
