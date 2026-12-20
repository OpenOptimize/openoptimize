// Writes one input file per real draft (numbered sentences and the facts) for the
// advice-only LLM judge, to a folder outside the repository: page text must not be
// committed (`judge-prep.ts --stamp <that folder>` then marks each saved answer with its
// input's hash). Only index.json, which binds each output to its draft by id, sentence
// count and input hash, is copied into m2-judge/. Throwaway spike code (#206).
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { checkOutputPath, loadDrafts } from './cases.ts'
import { splitSentences } from './text.ts'

export interface JudgeEntry {
  id: string
  draft: string
  keyword: string
  kind: string
  /** Sentences in the draft: every cited sentence number is below this. */
  n: number
  facts: string[]
  /** SHA-256 of the input file the judge read. */
  sha256: string
}

export function judgeInput(sentences: string[], facts: { id: string; text: string }[]): string {
  return `DRAFT\n${sentences.map((x, j) => `[${j}] ${x}`).join('\n')}\n\nFACTS\n${facts.map((f) => `${f.id}: ${f.text}`).join('\n')}\n`
}

export const sha = (text: string) => crypto.createHash('sha256').update(text, 'utf8').digest('hex')

/**
 * Writes into each saved answer the hash of the input file with the same name in the
 * folder the judge was given. It trusts that name: an answer saved under the wrong name
 * before stamping, for a draft with the same facts, would pass. After stamping, compare.ts
 * refuses an answer whose hash is not its draft's.
 */
function stamp(inputs: string) {
  const out = path.join(path.dirname(new URL(import.meta.url).pathname), '..', '..', 'm2-judge', 'out')
  for (const f of fs.readdirSync(out).filter((x) => x.endsWith('.json'))) {
    const answer = JSON.parse(fs.readFileSync(path.join(out, f), 'utf8'))
    const input_sha256 = sha(fs.readFileSync(path.join(inputs, f.replace(/\.json$/, '.txt')), 'utf8'))
    fs.writeFileSync(path.join(out, f), JSON.stringify({ input_sha256, labels: answer.labels }))
  }
}

if (import.meta.url === `file://${process.argv[1]}` && process.argv[2] === '--stamp') stamp(process.argv[3])
else if (import.meta.url === `file://${process.argv[1]}`) {
  if (!process.argv[2]) throw new Error('usage: judge-prep.ts <folder outside the repository>')
  const dir = checkOutputPath(process.argv[2])
  fs.mkdirSync(dir, { recursive: true })
  const { drafts } = loadDrafts()
  const index: JudgeEntry[] = drafts
    .filter((d) => d.set === 'real')
    .map((d, i) => {
      const id = `d${String(i).padStart(2, '0')}`
      const s = splitSentences(d.text)
      const body = judgeInput(s, d.facts)
      // Checked per file too, so a link planted in the folder cannot redirect it.
      fs.writeFileSync(checkOutputPath(path.join(dir, `${id}.txt`)), body)
      return { id, draft: d.id, keyword: d.keyword, kind: d.kind, n: s.length, facts: d.facts.map((f) => f.id), sha256: sha(body) }
    })
  fs.writeFileSync(checkOutputPath(path.join(dir, 'index.json')), JSON.stringify(index, null, 1))
  console.log(`${index.length} drafts written to ${dir}`)
}
