// One command, prints the results tables for #203. No search or AI service calls:
// the only network use is the one-off download of the two public model files.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadModels, matchDraft, EMBED_MODEL, NLI_MODEL, TOP_K } from "./match.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixtureDir = path.join(here, "..", "fixtures");
const LABELS = ["covered", "contradicted", "missing"];
const RUNS = Number(process.env.RUNS ?? 5);

const mb = (bytes) => Math.round(bytes / 1024 / 1024); // MiB
const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
const words = (t) => t.split(/\s+/).filter(Boolean).length;

const fixtures = fs
  .readdirSync(fixtureDir)
  .filter((f) => f.endsWith(".json"))
  .sort()
  .map((f) => ({ file: f, ...JSON.parse(fs.readFileSync(path.join(fixtureDir, f), "utf8")) }));

console.log(`# AI match spike (#203)`);
console.log(`node ${process.version}, ${os.cpus()[0].model} x${os.cpus().length}, ${mb(os.totalmem())} MiB RAM, ${os.platform()} ${os.arch()}`);
console.log(`load average at start (1/5/15 min): ${os.loadavg().map((x) => x.toFixed(1)).join(" / ")}, NLI batch ${process.env.BATCH ?? 8}`);
console.log(`models: ${EMBED_MODEL}, ${NLI_MODEL} (fp32, cpu)\n`);

// Cold start: a fresh process with the model files already on disk. "Process time to loaded"
// includes starting node and importing transformers.js and onnxruntime.
const rss0 = process.memoryUsage().rss;
const tLoad = performance.now();
const models = await loadModels();
const loadMs = performance.now() - tLoad;
const uptimeLoaded = process.uptime();
const rssLoaded = process.memoryUsage().rss;

// Time per draft: 1,000 and 3,000 words against 30 facts. The 3,000-word draft cycles the
// ~1,600 words of page drafts, so its text repeats.
const facts30 = fixtures.slice(0, 3).flatMap((f) => f.facts.map((x) => x.text));
const pool = fixtures.map((f) => f.drafts.page.text);
function draftOfWords(n) {
  const sentences = pool.join(" ").split(/(?<=[.!?])\s+/);
  const out = [];
  let count = 0;
  for (let i = 0; count < n; i++) {
    const s = sentences[i % sentences.length];
    out.push(s);
    count += words(s);
  }
  return out.join(" ");
}

// The first real draft after load, timed on its own so it is not hidden inside the medians.
const firstDraft = draftOfWords(1000);
const tFirst = performance.now();
await matchDraft(models, firstDraft, facts30);
const firstMs = performance.now() - tFirst;
const rssFirst = process.memoryUsage().rss;
const timing = [];
for (const n of [1000, 3000]) {
  const draft = draftOfWords(n);
  const runs = [];
  const cpu0 = process.cpuUsage();
  for (let i = 0; i < RUNS; i++) runs.push((await matchDraft(models, draft, facts30)).ms);
  const cpu = process.cpuUsage(cpu0);
  const cpuSeconds = (cpu.user + cpu.system) / 1e6 / RUNS;
  const last = await matchDraft(models, draft, facts30);
  timing.push({
    words: words(draft),
    facts: facts30.length,
    passages: last.passages,
    pairs: last.pairs,
    total: median(runs.map((r) => r.total)),
    embed: median(runs.map((r) => r.embed)),
    nli: median(runs.map((r) => r.nli)),
    cpuSeconds,
    min: Math.min(...runs.map((r) => r.total)),
    max: Math.max(...runs.map((r) => r.total)),
  });
}
const peakTimingMb = mb(process.resourceUsage().maxRSS * 1024);
const rssAfter = process.memoryUsage().rss;
globalThis.gc?.(); // only moves the number if node ran with --expose-gc, which the npm script does
const rssAfterGc = process.memoryUsage().rss;

console.log(`## Cost`);
console.log(`| measure | value |\n|---|---|`);
console.log(`| model load alone, files on disk | ${(loadMs / 1000).toFixed(2)} s |`);
console.log(`| process start to models loaded (includes imports) | ${uptimeLoaded.toFixed(2)} s |`);
console.log(`| first 1,000-word draft, 30 facts, right after load | ${(firstMs / 1000).toFixed(2)} s |`);
console.log(`| process start to first draft matched | ${(uptimeLoaded + firstMs / 1000).toFixed(2)} s |`);
console.log(`| RSS before load | ${mb(rss0)} MiB |`);
console.log(`| RSS with both models loaded, no inference yet | ${mb(rssLoaded)} MiB |`);
console.log(`| RSS after the first draft | ${mb(rssFirst)} MiB |`);
console.log(`| RSS after the timing runs | ${mb(rssAfter)} MiB |`);
console.log(`| RSS after a forced garbage collection | ${mb(rssAfterGc)} MiB |`);
console.log(`| peak RSS so far (includes model load) | ${peakTimingMb} MiB |`);
console.log(`\n## Time per draft (median of ${RUNS}, ${facts30.length} facts, ${TOP_K} passages per fact)`);
console.log(`| words | passages | NLI pairs | embed | NLI | total | min–max | CPU time |\n|---|---|---|---|---|---|---|---|`);
for (const t of timing)
  console.log(`| ${t.words} | ${t.passages} | ${t.pairs} | ${(t.embed / 1000).toFixed(2)} s | ${(t.nli / 1000).toFixed(2)} s | ${(t.total / 1000).toFixed(2)} s | ${(t.min / 1000).toFixed(2)}–${(t.max / 1000).toFixed(2)} s | ${t.cpuSeconds.toFixed(1)} s |`);

if (process.env.TIMING_ONLY) process.exit(0);

const confusion = Object.fromEntries(LABELS.map((a) => [a, Object.fromEntries(LABELS.map((b) => [b, 0]))]));
const perDraft = [];
const wrong = [];
for (const fx of fixtures) {
  for (const [kind, draft] of Object.entries(fx.drafts)) {
    const { results } = await matchDraft(models, draft.text, fx.facts.map((f) => f.text));
    let ok = 0;
    results.forEach((r, i) => {
      const truth = draft.labels[fx.facts[i].id];
      confusion[truth][r.label]++;
      if (truth === r.label) ok++;
      else
        wrong.push({
          keyword: fx.keyword, kind, fact: r.fact, truth, got: r.label,
          entail: +r.entailment.toFixed(2), contra: +r.contradiction.toFixed(2), passage: r.passage,
        });
    });
    perDraft.push({ keyword: fx.keyword, kind, ok, n: results.length });
  }
}

const total = perDraft.reduce((a, d) => a + d.n, 0);
const right = perDraft.reduce((a, d) => a + d.ok, 0);
console.log(`\n## Accuracy (${fixtures.length} keywords × 2 drafts, ${total} labelled fact × draft cases): ${right}/${total} = ${((100 * right) / total).toFixed(1)}%`);
console.log(`\nConfusion (rows: label, columns: predicted)`);
console.log(`| label \\ predicted | covered | contradicted | missing | recall |\n|---|---|---|---|---|`);
for (const a of LABELS) {
  const n = LABELS.reduce((s, b) => s + confusion[a][b], 0);
  console.log(`| ${a} (${n}) | ${LABELS.map((b) => confusion[a][b]).join(" | ")} | ${n ? ((100 * confusion[a][a]) / n).toFixed(0) : "–"}% |`);
}
console.log(`\n| predicted | count | precision |\n|---|---|---|`);
for (const b of LABELS) {
  const n = LABELS.reduce((s, a) => s + confusion[a][b], 0);
  console.log(`| ${b} | ${n} | ${n ? ((100 * confusion[b][b]) / n).toFixed(0) : "–"}% |`);
}
console.log(`\nPeak RSS, whole run including accuracy: ${mb(process.resourceUsage().maxRSS * 1024)} MiB`);
console.log(`Load average at end (1/5/15 min): ${os.loadavg().map((x) => x.toFixed(1)).join(" / ")}`);
console.log(`\nBy draft kind`);
for (const kind of ["page", "planted"]) {
  const ds = perDraft.filter((d) => d.kind === kind);
  console.log(`- ${kind}: ${ds.reduce((s, d) => s + d.ok, 0)}/${ds.reduce((s, d) => s + d.n, 0)}`);
}
console.log(`\nMistakes (${wrong.length})`);
for (const w of wrong)
  console.log(`- [${w.keyword} / ${w.kind}] label ${w.truth}, got ${w.got} (E ${w.entail}, C ${w.contra}): "${w.fact}" ← "${w.passage}"`);

if (process.env.JSON_OUT) fs.writeFileSync(process.env.JSON_OUT, JSON.stringify({ timing, confusion, perDraft, wrong }, null, 2));
