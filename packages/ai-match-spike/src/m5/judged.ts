// The judges' grades and orders by draft (#208), and the sums that compare a number with them.
import fs from 'node:fs'
import path from 'node:path'
import { setDir, type Part } from './drafts.ts'

type Letters = Record<string, { grades: Record<string, number>; order: string[] }>
export interface Judged {
  /** Mean of the two judges' grades, 1 to 10. */
  grade: number
  each: number[]
  /** Place in its keyword's four, by each judge: 0 is best. */
  place: number[]
}

export function judged(part: Part): Record<string, Judged> {
  const read = <T>(f: string): T => JSON.parse(fs.readFileSync(path.join(setDir, f), 'utf8')) as T
  const key = read<Record<string, Record<string, string>>>(`judge-key-${part}.json`)
  const said = read<Record<'codex' | 'claude', Letters>>(`judges-${part}.json`)
  const out: Record<string, Judged> = {}
  for (const [file, letters] of Object.entries(key))
    for (const [letter, id] of Object.entries(letters)) {
      const mine = [said.codex[file], said.claude[file]]
      const each = mine.map((m) => m.grades[letter]), place = mine.map((m) => m.order.indexOf(letter))
      if (each.some((g) => !(g >= 1 && g <= 10)) || place.some((p) => p < 0)) throw new Error(`${file} ${letter}: a judge's answer is missing`)
      out[id] = { grade: (each[0] + each[1]) / 2, each, place }
    }
  return out
}

export interface Item { id: string; keyword: string }
/** Of the pairs both judges put the same way round, how many the number puts that way too. A tie counts as half. */
export function agreement(items: Item[], j: Record<string, Judged>, value: (id: string) => number): { right: number; pairs: number; all: number } {
  let right = 0, pairs = 0, all = 0
  for (const [i, a] of items.entries()) for (const b of items.slice(i + 1)) {
    if (a.keyword !== b.keyword) continue
    all++
    const way = [0, 1].map((k) => Math.sign(j[b.id].place[k] - j[a.id].place[k]))
    if (way[0] !== way[1]) continue
    pairs++
    const mine = Math.sign(value(a.id) - value(b.id))
    right += mine === way[0] ? 1 : mine === 0 ? 0.5 : 0
  }
  return { right, pairs, all }
}

function ranks(x: number[]): number[] {
  const order = [...x].sort((a, b) => a - b)
  return x.map((v) => (order.indexOf(v) + order.lastIndexOf(v)) / 2)
}
/** Spearman's rank correlation, ties sharing a rank. NaN when either side never varies. */
export function correlation(x: number[], y: number[]): number {
  const [a, b] = [ranks(x), ranks(y)]
  const mean = (v: number[]) => v.reduce((p, q) => p + q, 0) / v.length
  const [ma, mb] = [mean(a), mean(b)]
  const top = a.reduce((s, v, i) => s + (v - ma) * (b[i] - mb), 0)
  return top / Math.sqrt(a.reduce((s, v) => s + (v - ma) ** 2, 0) * b.reduce((s, v) => s + (v - mb) ** 2, 0))
}
