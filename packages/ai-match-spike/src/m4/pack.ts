// The requests one full check of a draft makes (#206): facts, a few at a time, with the sentences of the draft
// closest to them. DataForSEO takes fewer than 500 characters a message (exactly 500 is refused), 10 earlier messages, one system message and
// one prompt, so a draft is never sent whole unless it is short. Throwaway spike code.
import type { Draft, Fact } from '../m2/cases.ts'
import { prepare, ranked } from './closest.ts'

export const MESSAGE = 499
/** Of the 10 earlier messages, how many hold sentences; the rest hold facts. */
const LINES = 7
const FACTS = 3

export interface Options {
  /** Facts in one request. */
  per: number
  /** Most sentences shown for one fact, before the ones shown for its neighbours. */
  k: number
}

export interface Request {
  draft: string
  facts: string[]
  /** The draft sentence behind each line number sent (line 1 is shown[0]). */
  shown: number[]
  system: string
  chain: string[]
  prompt: string
}

export const SYSTEM =
  'You check which facts a draft already tells its reader. Use only the numbered draft lines, never what you know. ' +
  'C (covered): someone who read the lines would know the fact\'s main point. Any wording counts, and so does a point spread over several lines. ' +
  'Reasons, examples, side details and one item of a longer list may be missing. ' +
  'X (contradicted): the lines say the opposite, or give an amount for the same thing that does not overlap. ' +
  'M (missing): the main point is not there.'

export const PROMPT =
  'Rules: amounts must agree: the same, in other units, or one range inside the other. "A or B" needs one of them; "A and B" needs both. A limit on who or when must be there. ' +
  'The lines must be about the same thing. If the main point is there in other words, answer C. ' +
  'If only the topic is there, answer M. Give every fact exactly one line and write nothing else: its letter, then C, X or M, then the numbers of the lines that decide it. Example:\nA C 3,4\nB M'

const letter = (i: number) => String.fromCharCode(65 + i)

/** Fills messages in order without splitting a line, cutting only a line longer than a message. */
function fill(lines: string[], messages: number): string[] | null {
  const out: string[] = []
  for (const l of lines) {
    const line = l.length > MESSAGE ? l.slice(0, MESSAGE - 1) + '…' : l
    const last = out[out.length - 1]
    if (last !== undefined && last.length + 1 + line.length <= MESSAGE) out[out.length - 1] = `${last}\n${line}`
    else out.push(line)
  }
  return out.length <= messages ? out : null
}

const HEAD = 'DRAFT LINES'

export function pack(d: Draft, o: Options): Request[] {
  const p = prepare(d.text)
  const groups: Fact[][] = []
  for (const f of d.facts) {
    const g = groups[groups.length - 1]
    if (g && g.length < o.per && fill(['FACTS', ...[...g, f].map((x, i) => `${letter(i)}: ${x.text}`)], FACTS)) g.push(f)
    else groups.push([f])
  }
  return groups.map((g) => {
    const lists = g.map((f) => ranked(p, f).slice(0, o.k))
    const chosen = new Set<number>()
    const text = (set: Set<number>) => [...set].sort((a, b) => a - b).map((s, i) => `${i + 1}. ${p.sentences[s]}`)
    let chain = fill([HEAD, 'none'], LINES)!
    // Every fact's best sentence, then every fact's second, until the messages are full.
    for (let r = 0; r < o.k; r++)
      for (const l of lists) {
        if (l[r] === undefined || chosen.has(l[r])) continue
        const more = new Set([...chosen, l[r]])
        const got = fill([HEAD, ...text(more)], LINES)
        if (!got) continue
        chosen.add(l[r])
        chain = got
      }
    return {
      draft: d.id,
      facts: g.map((f) => f.id),
      shown: [...chosen].sort((a, b) => a - b),
      system: SYSTEM,
      chain: [...chain, ...fill(['FACTS', ...g.map((f, i) => `${letter(i)}: ${f.text}`)], FACTS)!],
      prompt: PROMPT,
    }
  })
}
