// The hand-check sheet (#206): 100 labelled cases for the maintainer, with our labels hidden.
//   sheet.ts make DIR      writes .cache/ai-match-spike/hand-check.html (it quotes pages, so it is never committed)
//   sheet.ts check FILE    compares the answers copied from the sheet with our labels
// DIR holds score.py's scores-HALF.json, for the passages to show when a fact is missing. Throwaway spike code.
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import type { Label } from '../m2/cases.ts'
import { splitSentences } from '../m2/text.ts'
import { loadSet, setDir, type Half, type Labels } from './cases.ts'

const WANT: Record<Label, number> = { covered: 40, missing: 40, contradicted: 20 }
const [mode, where] = process.argv.slice(2)
const labelsOf = (h: Half): Labels => JSON.parse(fs.readFileSync(path.join(setDir, `labels-${h}.json`), 'utf8'))
const order = (s: string) => createHash('sha256').update(s).digest('hex')
const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')
const HALVES: Half[] = ['tune', 'held-out']

if (mode === 'check') {
  const answers: Record<string, Label> = JSON.parse(fs.readFileSync(where, 'utf8'))
  const ours = new Map(HALVES.flatMap((h) => Object.entries(labelsOf(h)).flatMap(([d, fs_]) => Object.entries(fs_).map(([f, l]) => [`${d}/${f}`, l.label] as const))))
  const all = Object.entries(answers)
  const same = all.filter(([k, v]) => ours.get(k) === v)
  console.log(`${same.length} of ${all.length} the same`)
  for (const [k, v] of all) if (ours.get(k) !== v) console.log(`${k}: you said ${v}, the test set says ${ours.get(k)}`)
} else if (mode === 'make') {
  const cases = HALVES.flatMap((half) => {
    const labels = labelsOf(half)
    const scores: { cases: { draft: string; fact: string; candidates: { at: number[]; s: Record<string, number> }[] }[] } = JSON.parse(fs.readFileSync(path.join(where, `scores-${half}.json`), 'utf8'))
    const near = new Map(scores.cases.map((c) => [`${c.draft}/${c.fact}`, c.candidates]))
    return loadSet(half).flatMap((d) => {
      const lines = splitSentences(d.text)
      return d.facts.map((f) => {
        const l = labels[d.id][f.id]
        const id = `${d.id}/${f.id}`
        const best = [...(near.get(id) ?? [])].sort((a, b) => b.s['minicheck-roberta'] - a.s['minicheck-roberta']).slice(0, 3).flatMap((c) => c.at)
        const at = [...new Set([...l.at, ...best])].sort((a, b) => a - b)
        return { id, kind: d.kind, label: l.label, keyword: d.keyword, fact: f.text, lines: at.map((i) => lines[i]).filter(Boolean) }
      })
    })
  }).sort((a, b) => (order(a.id) < order(b.id) ? -1 : 1))
  // Published pages first: planted drafts only make up the contradictions pages do not have.
  const pick = (Object.keys(WANT) as Label[]).flatMap((l) => cases.filter((c) => c.label === l).sort((a, b) => Number(a.kind === 'planted') - Number(b.kind === 'planted')).slice(0, WANT[l]))
  pick.sort((a, b) => (order(a.id) < order(b.id) ? -1 : 1))
  const card = (c: (typeof pick)[number], i: number) => `<section data-id="${esc(c.id)}"><small>${i + 1} of ${pick.length} · ${esc(c.keyword)}</small><h2>${esc(c.fact)}</h2><ul>${c.lines.map((t) => `<li>${esc(t)}</li>`).join('')}</ul><p>${(['covered', 'contradicted', 'missing'] as const).map((v) => `<label><input type="radio" name="c${i}" value="${v}"> ${v}</label>`).join('')}</p></section>`
  const html = `<!DOCTYPE html><html lang="en-AU"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>AI fact check</title>
<style>body{font:17px/1.5 system-ui;max-width:46rem;margin:0 auto;padding:1rem;color:#222;background:#fff}section{border-top:1px solid #ccc;padding:1rem 0}h2{font-size:1.15rem;margin:.3rem 0}label{margin-right:1.2rem}small,li{color:#555}header{position:sticky;top:0;background:#fff;padding:.5rem 0}button{font:inherit;padding:.3rem .8rem}</style>
<header><b id="n"></b> <button id="copy">Copy my answers</button></header>
<h1>Does the draft say this?</h1>
<p>Each card has a fact and the closest lines from one draft. The lines are not always next to each other.</p>
<ul><li><b>Covered:</b> a reader of these lines would come away with the fact. The wording can differ and small extras can be missing, but amounts and conditions must match.</li><li><b>Contradicted:</b> the lines say something that cannot be true if the fact is.</li><li><b>Missing:</b> anything else, including half a fact.</li></ul>
<p>Answers are kept in this browser. Stop whenever you like, then use "Copy my answers" and paste them back.</p>
${pick.map(card).join('\n')}
<script>const k='ai-fact-check',a=JSON.parse(localStorage.getItem(k)||'{}'),show=()=>n.textContent=Object.keys(a).length+' of ${pick.length} answered';
document.querySelectorAll('section').forEach(s=>s.querySelectorAll('input').forEach(i=>{i.checked=a[s.dataset.id]===i.value;i.onchange=()=>{a[s.dataset.id]=i.value;localStorage.setItem(k,JSON.stringify(a));show()}}));show();
copy.onclick=()=>{const t=document.createElement('textarea');t.value=JSON.stringify(a);document.body.append(t);t.select();document.execCommand('copy');t.remove();copy.textContent='Copied'}</script></html>`
  const out = path.join(setDir, '..', '..', '..', '.cache', 'ai-match-spike', 'hand-check.html')
  fs.mkdirSync(path.dirname(out), { recursive: true })
  fs.writeFileSync(out, html)
  console.log(out, Object.fromEntries((Object.keys(WANT) as Label[]).map((l) => [l, pick.filter((c) => c.label === l).length])), 'planted', pick.filter((c) => c.kind === 'planted').length)
} else throw new Error('usage: sheet.ts make DIR | check FILE')
