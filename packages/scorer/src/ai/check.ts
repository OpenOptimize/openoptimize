// What a small language model is asked when a writer checks a draft, and how its reply is read
// (docs/decisions/0074). Nothing here calls a model: the server sends these requests and hands back
// the replies. The model only labels facts. It never gives a number.
//
// DataForSEO takes at most 10 earlier messages and refuses one of 500 characters, so a draft goes as
// the sentences closest to each fact, never whole unless it is short. Server only: which sentences
// are closest uses a logarithm, which JavaScript engines may round differently.
import { agrees, contentStems, quantities, splitSentences, type Quantity } from './words.ts'

/** The longest message sent, as DataForSEO counts it. */
export const MESSAGE = 499
/** Of the 10 earlier messages, how many hold sentences; the rest hold facts. */
const LINES = 7
const FACTS = 3
/** Facts in one request, and the most sentences picked for each. */
const PER = 4
const CLOSEST = 10

export type AiLabel = 'covered' | 'contradicted' | 'missing'
/** What the model said of a fact, and the draft's sentences it pointed at. */
export type AiTick = { label: AiLabel; quotes: string[] }

export type AiRequest = {
  facts: string[]
  /** The sentence behind each line number sent: line 1 is shown[0]. */
  shown: string[]
  system: string
  chain: string[]
  prompt: string
}

const SYSTEM =
  'You check which facts a draft already tells its reader. Use only the numbered draft lines, never what you know. ' +
  "C (covered): someone who read the lines would know the fact's main point. Any wording counts, and so does a point spread over several lines. " +
  'Reasons, examples, side details and one item of a longer list may be missing. ' +
  'X (contradicted): the lines say the opposite, or give an amount for the same thing that does not overlap. ' +
  'M (missing): the main point is not there.'

const PROMPT =
  'Rules: amounts must agree: the same, in other units, or one range inside the other. "A or B" needs one of them; "A and B" needs both. A limit on who or when must be there. ' +
  'The lines must be about the same thing. If the main point is there in other words, answer C. ' +
  'If only the topic is there, answer M. Give every fact exactly one line and write nothing else: its letter, then C, X or M, then the numbers of the lines that decide it. Example:\nA C 3,4\nB M'

const letter = (i: number) => String.fromCharCode(65 + i)

/** Cut to a message's length, never through the middle of a character. */
function cut(line: string): string {
  if (line.length <= MESSAGE) return line
  const end = /[\uD800-\uDBFF]/.test(line[MESSAGE - 2]!) ? MESSAGE - 2 : MESSAGE - 1
  return line.slice(0, end) + '…'
}

/** Lines put into as few messages as they fit, in order, or null when they need more than `messages`. */
function fill(lines: string[], messages: number): string[] | null {
  const out: string[] = []
  for (const l of lines) {
    const line = cut(l)
    const last = out[out.length - 1]
    if (last !== undefined && last.length + 1 + line.length <= MESSAGE) out[out.length - 1] = `${last}\n${line}`
    else out.push(line)
  }
  return out.length <= messages ? out : null
}

type Window = { at: number[]; stems: Set<string>; amounts: Quantity[] }
type Read = { sentences: string[]; windows: Window[]; weight: (stem: string) => number }

function read(text: string): Read {
  const sentences = splitSentences(text)
  const stems = sentences.map((s) => new Set(contentStems(s)))
  const seen = new Map<string, number>()
  for (const set of stems) for (const s of set) seen.set(s, (seen.get(s) ?? 0) + 1)
  // Every run of one to three sentences: a point can be spread over a few.
  const windows: Window[] = []
  for (let n = 1; n <= 3; n++)
    for (let i = 0; i + n <= sentences.length; i++) {
      const at = Array.from({ length: n }, (_, k) => i + k)
      windows.push({ at, stems: new Set(at.flatMap((j) => [...stems[j]!])), amounts: quantities(at.map((j) => sentences[j]).join(' ')) })
    }
  // A word in most of the draft's sentences (the topic) says little; one in a single sentence says a lot.
  return { sentences, windows, weight: (stem) => Math.log(1 + (sentences.length + 1) / ((seen.get(stem) ?? 0) + 0.5)) }
}

/** The numbers of the sentences closest to a fact, best first: its words, weighted by how rare they are here, and its amounts. */
function closest(draft: Read, fact: string): number[] {
  const stems = [...new Set(contentStems(fact))].map((s) => ({ s, w: draft.weight(s) }))
  const total = stems.reduce((n, x) => n + x.w, 0) || 1
  const amounts = quantities(fact)
  const best = new Map<number, number>()
  for (const w of draft.windows) {
    let got = stems.reduce((n, x) => n + (w.stems.has(x.s) ? x.w : 0), 0) / total
    if (amounts.length) {
      got += (0.25 * amounts.filter((f) => w.amounts.some((q) => agrees(f, q))).length) / amounts.length
      // An amount of the same kind is worth showing even when it disagrees: it may contradict the fact.
      got += (0.15 * amounts.filter((f) => f.dim !== 'count' && w.amounts.some((q) => q.dim === f.dim)).length) / amounts.length
    }
    // A sentence is as good as itself, or nearly as good as the pair or three it completes.
    const score = w.at.length === 1 ? got : 0.9 * (got - 0.12 * (w.at.length - 1))
    for (const i of w.at) best.set(i, Math.max(best.get(i) ?? 0, score))
  }
  return [...best].filter(([, s]) => s > 0.05).sort((a, b) => b[1] - a[1] || a[0] - b[0]).map(([i]) => i)
}

const factLines = (facts: string[]) => ['FACTS', ...facts.map((f, i) => `${letter(i)}: ${f}`)]

/** The requests one check makes. `alone` asks about each fact by itself, for those a first reply left out. */
export function requestsFor(facts: string[], text: string, alone = false): AiRequest[] {
  const draft = read(text)
  const groups: string[][] = []
  for (const f of facts) {
    const g = groups[groups.length - 1]
    if (g && !alone && g.length < PER && fill(factLines([...g, f]), FACTS)) g.push(f)
    else groups.push([f])
  }
  return groups.map((g) => {
    const lists = g.map((f) => closest(draft, f).slice(0, CLOSEST))
    const chosen = new Set<number>()
    const lines = (set: Set<number>) => ['DRAFT LINES', ...[...set].sort((a, b) => a - b).map((s, i) => `${i + 1}. ${draft.sentences[s]}`)]
    let chain = ['DRAFT LINES\nnone']
    // Every fact's closest sentence, then every fact's second, until the messages are full.
    for (let r = 0; r < CLOSEST; r++)
      for (const l of lists) {
        const at = l[r]
        if (at === undefined || chosen.has(at)) continue
        const got = fill(lines(new Set([...chosen, at])), LINES)
        if (!got) continue
        chosen.add(at)
        chain = got
      }
    return {
      facts: g,
      shown: [...chosen].sort((a, b) => a - b).map((i) => draft.sentences[i]!),
      system: SYSTEM,
      chain: [...chain, ...fill(factLines(g), FACTS)!],
      prompt: PROMPT,
    }
  })
}

const LABELS: Record<string, AiLabel> = { C: 'covered', X: 'contradicted', M: 'missing' }

/** Each fact's label from a reply, in the request's order, or null for one it left out. */
export function readReply(reply: string, request: Pick<AiRequest, 'facts' | 'shown'>): (AiTick | null)[] {
  const out: (AiTick | null)[] = request.facts.map(() => null)
  for (const line of reply.split('\n')) {
    const m = line.match(/^\W*([A-Z])\W+([CXM])\b[^\d]*([\d,\s and–-]*)/)
    if (!m) continue
    const i = m[1]!.charCodeAt(0) - 65
    if (i >= out.length || out[i]) continue
    const at = new Set<number>()
    for (const [, a, z] of m[3]!.matchAll(/(\d+)(?:\s*[–-]\s*(\d+))?/g))
      for (let n = Math.max(1, Number(a)); n <= Math.min(Number(z ?? a), request.shown.length); n++) at.add(n - 1)
    out[i] = { label: LABELS[m[2]!]!, quotes: [...at].map((n) => request.shown[n]!) }
  }
  return out
}
