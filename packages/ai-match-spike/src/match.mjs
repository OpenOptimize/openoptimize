// The matcher under test: bge-small picks the 3 closest passages per fact, the
// NLI model labels each fact covered, contradicted or missing. Throwaway spike code (#203).
import { AutoModelForSequenceClassification, AutoTokenizer, env, pipeline } from "@huggingface/transformers";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
// Model files are third-party downloads: keep them under the git-ignored .cache/.
env.cacheDir = path.join(root, ".cache", "models");

export const EMBED_MODEL = "Xenova/bge-small-en-v1.5";
export const NLI_MODEL = "Xenova/nli-deberta-v3-base";
// bge expects this prefix on the query side of a search, not on the passages.
const QUERY_PREFIX = "Represent this sentence for searching relevant passages: ";
export const TOP_K = 3;
export const THRESHOLD = 0.5;

export async function loadModels() {
  const embed = await pipeline("feature-extraction", EMBED_MODEL, { dtype: "fp32", device: "cpu" });
  // The text-classification pipeline takes one string, not a premise and hypothesis pair
  // (it returned the same scores for every pair), so use the tokenizer and model directly.
  const tokenizer = await AutoTokenizer.from_pretrained(NLI_MODEL);
  const model = await AutoModelForSequenceClassification.from_pretrained(NLI_MODEL, { dtype: "fp32", device: "cpu" });
  const id2label = model.config.id2label;
  const names = Object.values(id2label).map((l) => String(l).toLowerCase());
  for (const need of ["entailment", "contradiction"])
    if (!names.includes(need)) throw new Error(`NLI model has no "${need}" label: ${names.join(", ")}`);
  const nli = async (pairs) => {
    const inputs = tokenizer(
      pairs.map((p) => p.text),
      { text_pair: pairs.map((p) => p.text_pair), padding: true, truncation: true, max_length: 512 },
    );
    const { logits } = await model(inputs);
    const [n, k] = logits.dims;
    return Array.from({ length: n }, (_, r) => {
      const row = Array.from(logits.data.slice(r * k, (r + 1) * k));
      const max = Math.max(...row);
      const exp = row.map((x) => Math.exp(x - max));
      const sum = exp.reduce((a, b) => a + b, 0);
      return Object.fromEntries(row.map((_, i) => [String(id2label[i]).toLowerCase(), exp[i] / sum]));
    });
  };
  return { embed, nli };
}

// A line break also ends a sentence: real pages put headings and list items on
// their own lines with no full stop. The hand-written drafts have none.
export function splitSentences(text) {
  return text
    .split(/(?<=[.!?])\s+|\s*\n\s*/)
    .map((s) => s.trim())
    .filter(Boolean);
}

// Sentences plus every adjacent pair, so a fact stated across two sentences still has a passage.
export function passagesOf(text) {
  const sentences = splitSentences(text);
  const passages = [...sentences];
  for (let i = 0; i + 1 < sentences.length; i++) passages.push(`${sentences[i]} ${sentences[i + 1]}`);
  return passages;
}

// passagesOf lists the n sentences first, then the n - 1 adjacent pairs.
export function sentencesOf(pi, count) {
  const n = (count + 1) / 2;
  return pi < n ? [pi] : [pi - n, pi - n + 1];
}

async function embedAll(embed, texts, batchSize = 32) {
  const out = [];
  for (let i = 0; i < texts.length; i += batchSize) {
    const t = await embed(texts.slice(i, i + batchSize), { pooling: "cls", normalize: true });
    const [n, d] = t.dims;
    for (let r = 0; r < n; r++) out.push(t.data.slice(r * d, (r + 1) * d));
  }
  return out;
}

const dot = (a, b) => {
  let s = 0;
  for (let i = 0; i < a.length; i++) s += a[i] * b[i];
  return s;
};

export function decide(scores) {
  if (scores.entailment >= THRESHOLD) return "covered";
  if (scores.contradiction >= THRESHOLD) return "contradicted";
  return "missing";
}

/**
 * The same rule, except a contradiction only counts when its passage is at least
 * `floor` similar to the fact (bge cosine, query prefix on the fact). Without a
 * floor this is `decide` over the fact's passages.
 */
export function decideWithFloor(pairs, floor = -Infinity, entailThreshold = THRESHOLD) {
  if (Math.max(...pairs.map((p) => p.entailment)) >= entailThreshold) return "covered";
  if (pairs.some((p) => p.contradiction >= THRESHOLD && p.sim >= floor)) return "contradicted";
  return "missing";
}

/** Match every fact against the draft. Returns per-fact results and a timing split. */
export async function matchDraft({ embed, nli }, draft, facts) {
  const t0 = performance.now();
  const passages = passagesOf(draft);
  if (!passages.length) throw new Error("the draft has no sentences to match");
  const [passageVecs, factVecs] = await Promise.all([
    embedAll(embed, passages),
    embedAll(embed, facts.map((f) => QUERY_PREFIX + f)),
  ]);
  const t1 = performance.now();

  const pairs = [];
  factVecs.forEach((fv, fi) => {
    const ranked = passageVecs
      .map((pv, pi) => ({ pi, sim: dot(fv, pv) }))
      .sort((a, b) => b.sim - a.sim)
      .slice(0, TOP_K);
    for (const { pi, sim } of ranked) pairs.push({ fi, passage: passages[pi], at: sentencesOf(pi, passages.length), sim });
  });

  const scored = [];
  const batchSize = Number(process.env.BATCH ?? 8);
  // Similar lengths together, so a batch pads to its longest pair and no further.
  const byLength = [...pairs].sort((a, b) => a.passage.length - b.passage.length);
  for (let i = 0; i < byLength.length; i += batchSize) {
    const batch = byLength.slice(i, i + batchSize);
    const res = await nli(batch.map((p) => ({ text: p.passage, text_pair: facts[p.fi] })));
    res.forEach((s, j) => scored.push({ ...batch[j], ...s }));
  }
  const t2 = performance.now();

  const results = facts.map((fact, fi) => {
    const mine = scored.filter((p) => p.fi === fi);
    const best = {
      entailment: Math.max(...mine.map((p) => p.entailment)),
      contradiction: Math.max(...mine.map((p) => p.contradiction)),
    };
    const label = decide(best);
    // Show the passage that drove the call: the most contradicting one for a contradiction.
    const key = label === "contradicted" ? "contradiction" : "entailment";
    const top = mine.reduce((a, b) => (b[key] > a[key] ? b : a));
    return {
      fact, label, ...best, passage: top.passage,
      pairs: mine.map(({ passage, at, sim, entailment, contradiction }) => ({ passage, at, sim, entailment, contradiction })),
    };
  });
  return { results, ms: { embed: t1 - t0, nli: t2 - t1, total: t2 - t0 }, passages: passages.length, pairs: pairs.length };
}
