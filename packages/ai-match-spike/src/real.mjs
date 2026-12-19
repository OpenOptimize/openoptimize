// One command for the real-page check of #203: runs the matcher on the hand-written set
// (fixtures/) and the real-page set (real/), and prints accuracy with and without a
// similarity floor on contradictions. The only network use is reading a ranking page that is
// not pinned under .cache/ yet (plain fetch first, Firecrawl only if that fails) and the
// one-off model download. No search or AI service is called.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { THRESHOLD, decideWithFloor, loadModels, matchDraft, splitSentences } from "./match.mjs";
import { pageProblem, pageTexts } from "./pages.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const LABELS = ["covered", "contradicted", "missing"];
// The best floor on the hand-written set (0.65 and 0.7 tie there; the lower keeps more
// contradictions), chosen before the real pages were run, then tested on them.
const FLOOR = Number(process.env.FLOOR ?? 0.65);
const SWEEP = [0.6, 0.65, 0.7, 0.75, 0.8, 0.85];

const readDir = (dir) =>
  fs
    .readdirSync(dir)
    .filter((f) => f.endsWith(".json"))
    .sort()
    .map((f) => ({ file: f, ...JSON.parse(fs.readFileSync(path.join(dir, f), "utf8")) }));

// Every case is one fact against one draft: { set, keyword, kind, fact, truth }.
const handWritten = readDir(path.join(here, "..", "fixtures"));
const real = readDir(path.join(here, "..", "real"));

const drafts = [];
for (const fx of handWritten)
  for (const [kind, d] of Object.entries(fx.drafts))
    drafts.push({ set: "hand-written", keyword: fx.keyword, kind, text: d.text, facts: fx.facts, labels: Object.fromEntries(Object.entries(d.labels).map(([id, label]) => [id, { label, at: [] }])) });

const pins = pageTexts(real.flatMap((fx) => fx.pages.map((p) => p.url)));
const changed = [];
for (const fx of real) {
  for (const page of fx.pages) {
    const pin = pins[page.url];
    const problem = pageProblem(page, pin);
    if (problem) {
      changed.push(`${page.url}: ${problem}`);
      continue;
    }
    const n = splitSentences(pin.text).length;
    if (n !== page.sentences) throw new Error(`${page.url}: ${n} sentences, labels written for ${page.sentences}`);
    drafts.push({ set: "real", keyword: fx.keyword, kind: "page", text: pin.text, facts: fx.facts, labels: page.labels });
  }
  drafts.push({ set: "real", keyword: fx.keyword, kind: "planted", text: fx.planted.text, facts: fx.facts, labels: fx.planted.labels });
}

console.log(`# AI match spike (#203): hand-written and real pages`);
const models = await loadModels();
const cases = [];
for (const d of drafts) {
  const { results } = await matchDraft(models, d.text, d.facts.map((f) => f.text));
  results.forEach((r, i) => {
    const { label, at } = d.labels[d.facts[i].id];
    // The real set says which sentences cover a fact, so a miss can be put down to retrieval
    // (some labelled sentence was not among the passages the model was shown) or to the
    // entailment score (all of them were).
    const seen = new Set(r.pairs.flatMap((p) => p.at));
    const shown = at.length ? at.every((j) => seen.has(j)) : null;
    cases.push({ set: d.set, keyword: d.keyword, kind: d.kind, fact: r.fact, truth: label, at, pairs: r.pairs, shown });
  });
}

function score(list, floor, threshold) {
  const m = Object.fromEntries(LABELS.map((a) => [a, Object.fromEntries(LABELS.map((b) => [b, 0]))]));
  for (const c of list) m[c.truth][decideWithFloor(c.pairs, floor, threshold)]++;
  const right = LABELS.reduce((s, a) => s + m[a][a], 0);
  const row = (a) => LABELS.reduce((s, b) => s + m[a][b], 0);
  const col = (b) => LABELS.reduce((s, a) => s + m[a][b], 0);
  const pct = (x, n) => (n ? `${Math.round((100 * x) / n)}%` : "–");
  return {
    m, right, n: list.length,
    acc: `${right}/${list.length} = ${((100 * right) / list.length).toFixed(1)}%`,
    recall: (a) => `${pct(m[a][a], row(a))} (${m[a][a]}/${row(a)})`,
    precision: (b) => `${pct(m[b][b], col(b))} (${m[b][b]}/${col(b)})`,
  };
}

function table(title, list) {
  const runs = [["no floor", -Infinity], [`floor ${FLOOR}`, FLOOR]].map(([name, f]) => [name, score(list, f)]);
  console.log(`\n## ${title}: ${list.length} cases`);
  console.log(`| rule | accuracy | covered recall | covered precision | contradicted recall | contradicted precision | missing recall | missing precision |`);
  console.log(`|---|---|---|---|---|---|---|---|`);
  for (const [name, s] of runs)
    console.log(`| ${name} | ${s.acc} | ${s.recall("covered")} | ${s.precision("covered")} | ${s.recall("contradicted")} | ${s.precision("contradicted")} | ${s.recall("missing")} | ${s.precision("missing")} |`);
  for (const [name, s] of runs) {
    console.log(`\n${name}, rows label, columns predicted`);
    console.log(`| label \\ predicted | covered | contradicted | missing |\n|---|---|---|---|`);
    for (const a of LABELS) console.log(`| ${a} | ${LABELS.map((b) => s.m[a][b]).join(" | ")} |`);
  }
}

const hw = cases.filter((c) => c.set === "hand-written");
const rp = cases.filter((c) => c.set === "real");
table("Hand-written set (the original spike)", hw);
table("Real set, all drafts", rp);
table("Real set, published pages only", rp.filter((c) => c.kind === "page"));
table("Real set, planted drafts only", rp.filter((c) => c.kind === "planted"));

console.log(`\n## Similarity floor sweep (accuracy; contradicted recall / precision)`);
console.log(`| floor | hand-written | hand-written contradicted | real | real contradicted |\n|---|---|---|---|---|`);
for (const f of [-Infinity, ...SWEEP]) {
  const a = score(hw, f);
  const b = score(rp, f);
  console.log(`| ${f === -Infinity ? "none" : f} | ${a.acc} | ${a.recall("contradicted")} / ${a.precision("contradicted")} | ${b.acc} | ${b.recall("contradicted")} / ${b.precision("contradicted")} |`);
}

console.log(`\n## Entailment threshold for covered, floor ${FLOOR} (accuracy; covered recall / precision)`);
console.log(`| threshold | hand-written | hand-written covered | real | real covered | published pages | pages covered |\n|---|---|---|---|---|---|---|`);
for (const t of [0.1, 0.3, 0.5, 0.7]) {
  const a = score(hw, FLOOR, t);
  const b = score(rp, FLOOR, t);
  const c = score(rp.filter((x) => x.kind === "page"), FLOOR, t);
  console.log(`| ${t} | ${a.acc} | ${a.recall("covered")} / ${a.precision("covered")} | ${b.acc} | ${b.recall("covered")} / ${b.precision("covered")} | ${c.acc} | ${c.recall("covered")} / ${c.precision("covered")} |`);
}

console.log(`\n## Real set: why covered facts were missed (no floor)`);
console.log(`| draft | covered facts | called covered | not called: every labelled sentence was among the passages | not called: some were not |\n|---|---|---|---|---|`);
for (const kind of ["page", "planted"]) {
  const cov = rp.filter((c) => c.kind === kind && c.truth === "covered");
  const hit = cov.filter((c) => decideWithFloor(c.pairs) === "covered").length;
  const shownMiss = cov.filter((c) => decideWithFloor(c.pairs) !== "covered" && c.shown).length;
  console.log(`| ${kind} | ${cov.length} | ${hit} | ${shownMiss} | ${cov.length - hit - shownMiss} |`);
}

const pagesRun = drafts.filter((d) => d.set === "real" && d.kind === "page").length;
const pagesListed = real.reduce((s, fx) => s + fx.pages.length, 0);
console.log(`\nReal pages run: ${pagesRun} of ${pagesListed}.`);
if (changed.length) console.log(`Pages left out because their text is not what was labelled:\n${changed.map((c) => `- ${c}`).join("\n")}`);

// A published page's own words are never printed, only the sentence numbers the labels use,
// so this output can be pasted into an issue.
console.log(`\n## Real-set mistakes at floor ${FLOOR}`);
const best = (pairs, key) => pairs.reduce((a, b) => (b[key] > a[key] ? b : a));
for (const c of rp) {
  const got = decideWithFloor(c.pairs, FLOOR);
  if (got === c.truth) continue;
  const e = best(c.pairs, "entailment");
  const k = best(c.pairs, "contradiction");
  const counted = c.pairs.filter((p) => p.contradiction >= THRESHOLD && p.sim >= FLOOR);
  const shown = got === "covered" ? e : got === "contradicted" ? best(counted, "contradiction") : e;
  // For a page, also give the sentences the labeller cited, to compare by hand.
  const where = c.kind === "page" ? `sentences ${shown.at.join("–")} (labelled at ${c.at.join(", ") || "none"})` : `"${shown.passage}"`;
  console.log(
    `- [${c.keyword} / ${c.kind}] label ${c.truth}, got ${got} (E ${e.entailment.toFixed(2)}, C ${k.contradiction.toFixed(2)} at sim ${k.sim.toFixed(2)}): "${c.fact}" ← ${where}`,
  );
}

if (process.env.JSON_OUT)
  fs.writeFileSync(
    process.env.JSON_OUT,
    JSON.stringify(
      cases.map(({ set, keyword, kind, fact, truth, pairs, shown }) => ({
        set, keyword, kind, fact, truth, shown,
        // Sentence numbers only: a page's text stays in the git-ignored cache.
        pairs: pairs.map(({ at, sim, entailment, contradiction }) => ({ at, sim, entailment, contradiction })),
      })),
      null,
      2,
    ),
  );
