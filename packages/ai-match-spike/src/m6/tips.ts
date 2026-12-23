// What the app would tell the writer (#208). Fixed wording from the ticks: no model writes a tip.
import { splitSentences } from '../m2/text.ts'
import type { Point } from './facts.ts'
import type { Asked } from './opening.ts'
import type { State, Tick } from './score.ts'

/** Points to add in one round, so there is a second round to test. */
export const ADD = 5
export const CHECK = 3

const UP_FRONT: Record<Asked, string> = {
  answer: 'Answer the question in your first two sentences.',
  specific: 'Put the main amount, time, price or step in your opening.',
  start: 'Cut the introduction. Make your first sentence part of the answer.',
}

export function tips(text: string, points: Point[], state: State[], ticks: Record<string, Tick>, opening: Record<Asked, number | null>): string[] {
  const lines = splitSentences(text)
  const order = points.map((p, i) => ({ p, s: state[i] })).sort((a, b) => b.p.weight - a.p.weight || b.p.answers - a.p.answers)
  const check = order.filter((x) => x.s === 'contradicted').slice(0, CHECK).map(({ p }) => {
    const f = p.facts.find((x) => ticks[x.id]?.label === 'contradicted')!
    const line = lines[ticks[f.id].at[0]]
    return `Check this. ${line ? `Your draft says: "${line}" ` : ''}${p.answers} AI answers say: "${f.text}" Change your draft only if it is wrong.`
  })
  const add = order.filter((x) => x.s === 'missing').slice(0, ADD).map(({ p }) => `Cover this in your own words${p.direct ? ' (it answers the question)' : ''}. ${p.answers} AI answers say: "${p.lead.text}"`)
  const copied = order.some((x) => x.s === 'copied') ? ['Say the pasted facts in your own words. Word-for-word copies do not count.'] : []
  const open = (['answer', 'specific', 'start'] as const).filter((q) => opening[q] === null).map((q) => UP_FRONT[q])
  return [...open, ...check, ...copied, ...add]
}
