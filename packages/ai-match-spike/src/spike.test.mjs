import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { decide, passagesOf, splitSentences } from "./match.mjs";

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
