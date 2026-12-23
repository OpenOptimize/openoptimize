// Citability, Structure and the opening by fixed rules on the draft's text alone (#208): no model, and nothing about which
// facts were ticked, so they can update as someone types. Each part is a share from 0 to 1. Throwaway spike code.
import type { Block } from '../../../scorer/src/types.ts'
import { isQuestion } from '../../../scorer/src/readiness.ts'
import { contentStems, quantities, splitSentences } from '../m2/text.ts'
import { asks, isDirect } from './facts.ts'
import { opening, QUESTIONS, type Asked } from './opening.ts'

export const CITABILITY = ['short', 'standsAlone', 'amounts', 'sources', 'subject'] as const
export const STRUCTURE = ['matching', 'questions', 'sections', 'lists'] as const
export type PartId = (typeof CITABILITY)[number] | (typeof STRUCTURE)[number]

export const BLOCK_WORDS = 60
export const QUOTE_WORDS = 40
export const SECTION_WORDS = 300
/** Full marks at these shares, about the middle of the first trials' 36 ranking pages. */
export const TARGET: Record<(typeof CITABILITY)[number], number> = { short: 0.85, standsAlone: 0.85, amounts: 0.25, sources: 0.03, subject: 0.6 }
/** The one rule that passed the cited-pages test (cited_stats.py), and so earns points. */
export const KEPT: readonly (typeof CITABILITY)[number][] = ['standsAlone']
const LINE_WORDS = 4
/** A line that opens by pointing back cannot be quoted alone. */
const POINTS_BACK = /^\W*(it|its|it['’]s|this|that|that['’]s|these|those|they|their|he|she|such|however|but|and|so|also|then|otherwise|instead)\b/i
/** Someone or something is named as the source. */
const SOURCE = /\baccording to\b|\b(recommends?|advises?|suggests?|found|says?|states?|reports?|estimates?) that\b|\b(recommended|advised|published) by\b|\b(study|studies|survey|researchers?|university|institute|government|department|council|foundation|association|dr|professor|prof)\b/i

const words = (s: string) => s.split(/\s+/).filter(Boolean).length
const heading = (b: Block) => /^h\d$/.test(b.type)
const share = (n: number, of: number) => (of ? n / of : 0)
const sum = (x: number[]) => x.reduce((a, b) => a + b, 0)

export function parts(keyword: string, blocks: Block[]): Record<PartId, number> {
  const body = blocks.filter((b) => !heading(b))
  const total = sum(body.map((b) => words(b.text)))
  const lines = body.flatMap((b) => splitSentences(b.text)).filter((s) => words(s) >= LINE_WORDS)
  const of = (test: (s: string) => boolean) => share(lines.filter(test).length, lines.length)
  const topic = [...new Set(contentStems(keyword))]
  const names = (s: string, need: number) => { const has = new Set(contentStems(s)); return topic.filter((w) => has.has(w)).length >= need }

  const subs = blocks.filter((b) => b.type === 'h2' || b.type === 'h3')
  const sections: number[] = []
  let loose = 0
  for (const b of blocks) {
    if (b.type === 'h2' || b.type === 'h3') sections.push(0)
    else if (heading(b)) continue
    else if (sections.length) sections[sections.length - 1] += words(b.text)
    else loose += words(b.text)
  }
  return {
    short: share(sum(body.map((b) => words(b.text)).filter((n) => n <= BLOCK_WORDS)), total),
    standsAlone: of((s) => words(s) <= QUOTE_WORDS && !POINTS_BACK.test(s) && !/\?\W*$/.test(s)),
    amounts: of((s) => quantities(s).length > 0),
    sources: of((s) => SOURCE.test(s)),
    subject: of((s) => names(s, 1)),
    matching: share(subs.filter((b) => names(b.text, topic.length / 2)).length, subs.length),
    questions: share(subs.filter((b) => isQuestion(b.text)).length, subs.length),
    sections: subs.length < 2 ? 0 : share(sum(sections.filter((n) => n <= SECTION_WORDS)), loose + sum(sections)),
    lists: share(sum(body.filter((b) => b.type === 'li').map((b) => words(b.text))), total),
  }
}

/** Words an instruction starts with. */
const ACTION = /^\W*(to [\w' -]+?, )?(first |then |start by |begin by )?(\w+ing )?(add|allow|apply|avoid|blot|boil|check|choose|clean|cook|cover|cut|dab|dry|empty|fill|find|fix|get|give|heat|hold|keep|leave|let|lift|make|mix|move|open|place|plant|pour|press|prune|put|remove|replace|rinse|rub|run|scrub|seal|set|soak|spray|sprinkle|start|stop|store|take|trap|turn|use|wait|wash|wipe|work)\b/i
/** Openings that put the answer off. */
const PUTS_OFF = /\?\W*$|^\W*(whether you|if you['’]ve ever|have you|do you|are you|did you|we all|we['’]ve all|there['’]?s nothing|there is nothing|nothing beats|few things|many (people|of us)|most of us|everyone|welcome|hi\b|hello|when it comes to|in this (article|guide|post)|this (article|guide|post)|read on|here (is|are|you)|let['’]s)|\b(is|are) (one of the|an? (popular|great|common|important|classic|favourite))\b|\b(in this (article|guide|post)|read on|below we|we['’]ll (show|look|explain|cover)|questions?)\b/i

/** The three opening questions by rule: which line of the first 100 words shows each, or null. */
export function openingByRule(keyword: string, blocks: Block[]): Record<Asked, number | null> {
  const lines = opening(blocks), kind = asks(keyword)
  const amount = (s: string) => kind !== 'other' && isDirect(kind, { id: '', text: s, samples: [] }, 1)
  const at = (test: (s: string) => boolean) => { const i = lines.findIndex((s) => !/\?\W*$/.test(s) && test(s)); return i < 0 ? null : i }
  const answers = (s: string) => (kind === 'other' ? ACTION.test(s) && words(s) >= LINE_WORDS : amount(s))
  const answer = at(answers), specific = at((s) => answers(s) || quantities(s).length > 0)
  return { answer, specific, start: (answer === 0 || specific === 0) && !PUTS_OFF.test(lines[0]) ? 0 : null }
}
export const agree = (a: Record<Asked, number | null>, b: Record<Asked, number | null>): boolean[] => QUESTIONS.map((q) => (a[q] === null) === (b[q] === null))

/** 0 to 1: the rules that earned their place, equally weighted. */
export function citability(keyword: string, blocks: Block[], kept: readonly (typeof CITABILITY)[number][]): number {
  const p = parts(keyword, blocks)
  return kept.length ? sum(kept.map((k) => Math.min(1, p[k] / TARGET[k]))) / kept.length : 0
}
