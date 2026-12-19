import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { decide, decideWithFloor, passagesOf, sentencesOf, splitSentences } from "./match.mjs";
import { pageProblem, safeCacheDir, sha256 } from "./pages.mjs";

const fixtureDir = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "fixtures");
const fixtures = fs
  .readdirSync(fixtureDir)
  .filter((f) => f.endsWith(".json"))
  .map((f) => ({ file: f, ...JSON.parse(fs.readFileSync(path.join(fixtureDir, f), "utf8")) }));
const LABELS = new Set(["covered", "contradicted", "missing"]);

test("sentences split on terminal punctuation", () => {
  assert.deepEqual(splitSentences("One. Two! Three? Four"), ["One.", "Two!", "Three?", "Four"]);
});

test("passages are sentences plus adjacent pairs", () => {
  assert.deepEqual(passagesOf("A. B. C."), ["A.", "B.", "C.", "A. B.", "B. C."]);
  assert.deepEqual(passagesOf("Only."), ["Only."]);
});

test("decision rule: covered, then contradicted, then missing, at 0.5", () => {
  assert.equal(decide({ entailment: 0.5, contradiction: 0.99 }), "covered");
  assert.equal(decide({ entailment: 0.49, contradiction: 0.5 }), "contradicted");
  assert.equal(decide({ entailment: 0.49, contradiction: 0.49 }), "missing");
});

test("ten keywords with ten facts and two labelled drafts each", () => {
  assert.equal(fixtures.length, 10);
  for (const fx of fixtures) {
    assert.equal(fx.facts.length, 10, fx.file);
    assert.deepEqual(Object.keys(fx.drafts).sort(), ["page", "planted"], fx.file);
    for (const draft of Object.values(fx.drafts)) {
      assert.deepEqual(Object.keys(draft.labels).sort(), fx.facts.map((f) => f.id).sort(), fx.file);
      for (const label of Object.values(draft.labels)) assert.ok(LABELS.has(label), `${fx.file}: ${label}`);
    }
  }
});

test("a planted draft differs from its page draft, and page drafts contain no contradictions", () => {
  for (const fx of fixtures) {
    assert.notEqual(fx.drafts.page.text, fx.drafts.planted.text, fx.file);
    assert.ok(!Object.values(fx.drafts.page.labels).includes("contradicted"), fx.file);
    assert.ok(Object.values(fx.drafts.planted.labels).includes("contradicted"), fx.file);
  }
});

test("a line break ends a sentence, so headings and list items stand alone", () => {
  assert.deepEqual(splitSentences("Heading\nFirst point. Second\n\n- item"), ["Heading", "First point.", "Second", "- item"]);
});

test("a contradiction only counts above the similarity floor", () => {
  const far = [{ sim: 0.6, entailment: 0.01, contradiction: 0.99 }];
  const near = [{ sim: 0.8, entailment: 0.01, contradiction: 0.99 }];
  assert.equal(decideWithFloor(far), "contradicted");
  assert.equal(decideWithFloor(far, 0.7), "missing");
  assert.equal(decideWithFloor(near, 0.7), "contradicted");
  assert.equal(decideWithFloor([...far, { sim: 0.5, entailment: 0.9, contradiction: 0 }], 0.7), "covered");
});

const realDir = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "real");
const real = fs
  .readdirSync(realDir)
  .filter((f) => f.endsWith(".json"))
  .map((f) => ({ file: f, ...JSON.parse(fs.readFileSync(path.join(realDir, f), "utf8")) }));

test("real set: ten keywords, none from the hand-written set", () => {
  assert.equal(real.length, 10);
  const handWritten = new Set(fixtures.map((f) => f.keyword));
  for (const fx of real) assert.ok(!handWritten.has(fx.keyword), fx.file);
});

test("real set: pages carry an address, date, hash and sentence count, never their text", () => {
  for (const fx of real) {
    assert.ok(fx.facts.length >= 10 && fx.facts.length <= 12, fx.file);
    assert.equal(fx.pages.length, 2, fx.file);
    for (const page of fx.pages) {
      assert.deepEqual(Object.keys(page).sort(), ["fetched", "labels", "rank", "sentences", "sha256", "url", "via"], fx.file);
      assert.match(page.sha256, /^[0-9a-f]{64}$/, fx.file);
      assert.match(page.fetched, /^\d{4}-\d{2}-\d{2}$/, fx.file);
      for (const l of Object.values(page.labels)) assert.deepEqual(Object.keys(l).sort(), ["at", "label"], fx.file);
    }
  }
});

test("real set: every fact is labelled against every draft, at sentences that exist", () => {
  for (const fx of real) {
    const drafts = [
      ...fx.pages.map((p) => ({ labels: p.labels, n: p.sentences })),
      { labels: fx.planted.labels, n: splitSentences(fx.planted.text).length },
    ];
    for (const d of drafts) {
      assert.deepEqual(Object.keys(d.labels).sort(), fx.facts.map((f) => f.id).sort(), fx.file);
      for (const l of Object.values(d.labels)) {
        assert.ok(LABELS.has(l.label), `${fx.file}: ${l.label}`);
        assert.equal(l.label === "missing", l.at.length === 0, `${fx.file}: ${JSON.stringify(l)}`);
        for (const i of l.at) assert.ok(Number.isInteger(i) && i >= 0 && i < d.n, `${fx.file}: sentence ${i}`);
      }
    }
    assert.ok(Object.values(fx.planted.labels).some((l) => l.label === "contradicted"), fx.file);
  }
});

test("a passage maps back to the sentences it was made from", () => {
  const passages = passagesOf("A. B. C.");
  assert.deepEqual(
    passages.map((_, i) => sentencesOf(i, passages.length)),
    [[0], [1], [2], [0, 1], [1, 2]],
  );
});

test("a page whose text has changed or could not be read is left out", () => {
  const page = { fetched: "2026-12-20", sha256: sha256("Same text.") };
  assert.equal(pageProblem(page, { text: "Same text." }), null);
  assert.match(pageProblem(page, { text: "Edited text." }), /text has changed since 2026-12-20/);
  assert.match(pageProblem(page, { text: null, error: "HTTP 403" }), /could not be read \(HTTP 403\)/);
  assert.match(pageProblem(page, undefined), /could not be read/);
});

test("pinned page text is only kept outside the repository or under its .cache", () => {
  const repo = "/work/openoptimize";
  assert.equal(safeCacheDir("/work/openoptimize/.cache", repo), true);
  assert.equal(safeCacheDir("/work/openoptimize/.cache/x", repo), true);
  assert.equal(safeCacheDir("/elsewhere/cache", repo), true);
  assert.equal(safeCacheDir("/work/openoptimize", repo), false);
  assert.equal(safeCacheDir("/work/openoptimize/packages/cache", repo), false);
  assert.equal(safeCacheDir("/work/openoptimize/..cache", repo), false);
});
