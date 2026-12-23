// What the score does when a brief has few facts (#208): random draws of 3, 6 and 12 from each page's own list.
//   BLOCKS=... node --experimental-strip-types src/m5/lists.ts practice|final
import { saved, trial, type Part } from './drafts.ts'
import { score } from './score.ts'

const DRAWS = 500
/** A small seeded generator, so a second run gives the same figures. */
function random(seed: number): () => number {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32
  }
}

const part = process.argv[2] as Part
const pages = trial(part).filter((d) => d.kind === 'page'), gemini = saved(part)
const next = random(208)
console.log('facts in full lists:', [...new Set(pages.map((d) => d.facts.length))].join(', '))
for (const n of [3, 6, 8, 10, 12]) {
  const moves: number[] = []
  for (const d of pages) {
    const full = score(d, gemini[d.id]).total
    for (let k = 0; k < DRAWS; k++) {
      const left = d.facts.map((_, i) => i)
      const drawn = Array.from({ length: n }, () => left.splice(Math.floor(next() * left.length), 1)[0]).sort((a, b) => a - b)
      moves.push(Math.abs(score(d, gemini[d.id], undefined, drawn.map((i) => d.facts[i])).total - full))
    }
  }
  moves.sort((a, b) => a - b)
  const within = (x: number) => ((100 * moves.filter((m) => m <= x).length) / moves.length).toFixed(0)
  console.log(`  ${String(n).padStart(2)} facts: average move ${(moves.reduce((a, b) => a + b, 0) / moves.length).toFixed(1)}, 9 in 10 within ${moves[Math.floor(moves.length * 0.9)]}, within 10 points ${within(10)}%`)
}
