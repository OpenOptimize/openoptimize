// The opening check (#208): three yes or no questions a small model answers about a draft's first 100 words,
// each with the line that shows it. The model never gives a number. Throwaway spike code.
import type { Block } from '../../../scorer/src/types.ts'
import { splitSentences } from '../m2/text.ts'

export const OPENING_WORDS = 100
export const QUESTIONS = ['answer', 'specific', 'start'] as const
export type Asked = (typeof QUESTIONS)[number]
export const POINTS: Record<Asked, number> = { answer: 10, specific: 5, start: 5 }
export interface Ask { system: string; chain: string[]; prompt: string; what: string; n?: number; tokens?: number }

const words = (s: string) => s.split(/\s+/).filter(Boolean).length

/** The sentences that start in the first 100 words, headings left out. */
export function opening(blocks: Block[]): string[] {
  const out: string[] = []
  let n = 0
  for (const b of blocks) {
    if (/^h\d$/.test(b.type)) continue
    for (const s of splitSentences(b.text)) {
      if (n >= OPENING_WORDS) return out
      out.push(s)
      n += words(s)
    }
  }
  return out
}

export const SYSTEM =
  'You check how an article opens. Use only the numbered lines, never what you know. Say N when you are not sure. ' +
  'It does not matter whether what the lines say is true.'

export function openingAsk(keyword: string, blocks: Block[], n = 1): Ask {
  const chain: string[] = []
  opening(blocks).forEach((s, i) => {
    const line = `${i + 1}. ${s}`.slice(0, 480)
    const last = chain[chain.length - 1]
    if (last !== undefined && last.length + line.length < 480) chain[chain.length - 1] = `${last}\n${line}`
    else chain.push(line)
  })
  chain.push(`THE READER ASKED: ${keyword}`)
  return {
    system: SYSTEM, chain, n, what: 'opening', tokens: 60,
    prompt:
      'A: Does a line answer what the reader asked, so they could stop reading there with the main answer?\n' +
      'B: Does a line give a specific amount, time, date, price, product or action that is part of the answer?\n' +
      'C: Is line 1 already about the answer, not a greeting, a scene, praise of the topic or a promise of what is coming?\n' +
      'Give each letter one line: the letter, Y or N, and the line number that shows it. Example:\nA Y 2\nB N\nC N',
  }
}

/** A yes counts only with a line that is really in the opening. */
export function readOpening(text: string, lines: number): Record<Asked, number | null> | null {
  const out = {} as Record<Asked, number | null>
  for (const [i, q] of QUESTIONS.entries()) {
    const m = text.match(new RegExp(`^\\W*${'ABC'[i]}\\W+([YN])\\w*\\W*(\\d+)?`, 'm'))
    if (!m) return null
    const at = q === 'start' ? 1 : Number(m[2])
    out[q] = m[1] === 'Y' && at >= 1 && at <= lines ? at - 1 : null
  }
  return out
}
