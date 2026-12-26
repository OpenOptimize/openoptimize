// The two parts of the AI search score read from the draft's text alone: "Answer up front" and
// "Clear and quotable" (docs/decisions/0074). Fixed rules, no model, so they follow the writer as
// they type. English only. Each rule's source is in docs/methodology/ai-score-evidence.md.
import type { Block } from '../types.ts'
import { asks, holds } from './points.ts'
import { asksSomething, contentStems, quantities, splitSentences, wordsIn } from './words.ts'

/** The opening is every sentence that starts in this many words. */
export const OPENING_WORDS = 100
/** A longer sentence is hard to lift out whole. */
export const QUOTE_WORDS = 40
export const SECTION_WORDS = 300
/** Fewer words than this is a label, not a sentence. */
const LINE_WORDS = 4
/** Full marks at these shares, about the middle of the ranking pages in the first trials. */
export const TARGETS = { headings: 0.33, sections: 0.86, sentences: 0.85 } as const

const POINTS_BACK = /^\W*(it|its|it['’]s|this|that|that['’]s|these|those|they|their|he|she|such|however|but|and|so|also|then|otherwise|instead)\b/i

/** Words an instruction starts with. */
const ACTION = /^\W*(to [\w' -]+?, )?(first |then |start by |begin by )?(\w+ing )?(add|allow|apply|avoid|blot|boil|check|choose|clean|cook|cover|cut|dab|dry|empty|fill|find|fix|get|give|heat|hold|keep|leave|let|lift|make|mix|move|open|place|plant|pour|press|prune|put|remove|replace|rinse|rub|run|scrub|seal|set|soak|spray|sprinkle|start|stop|store|take|trap|turn|use|wait|wash|wipe|work)\b/i
/** Openings that put the answer off. */
const PUTS_OFF = /^\W*(whether you|if you['’]ve ever|have you|do you|are you|did you|we all|we['’]ve all|there['’]?s nothing|there is nothing|nothing beats|few things|many (people|of us)|most of us|everyone|welcome|hi\b|hello|when it comes to|in this (article|guide|post)|this (article|guide|post)|read on|here (is|are|you)|let['’]s)|\b(is|are) (one of the|an? (popular|great|common|important|classic|favourite))\b|\b(in this (article|guide|post)|read on|below we|we['’]ll (show|look|explain|cover)|questions?)\b/i

const isHeading = (b: Block) => b.type === 'h1' || b.type === 'h2' || b.type === 'h3'
const isSub = (b: Block) => b.type === 'h2' || b.type === 'h3'
const share = (n: number, of: number) => (of ? n / of : 0)

/** The sentences that start in the first 100 words, headings left out. */
export function openingOf(blocks: Block[]): string[] {
  const out: string[] = []
  let n = 0
  for (const b of blocks) {
    if (isHeading(b)) continue
    for (const s of splitSentences(b.text)) {
      if (n >= OPENING_WORDS) return out
      out.push(s)
      n += wordsIn(s)
    }
  }
  return out
}

/** The line that passes each opening check, or null. */
export type Opening = { answer: string | null; specific: string | null; start: string | null }

export function readOpening(keyword: string, blocks: Block[]): Opening {
  const lines = openingOf(blocks)
  const kind = asks(keyword)
  const answers = (s: string) => (kind === 'other' ? ACTION.test(s) && wordsIn(s) >= LINE_WORDS : holds(kind, s))
  const first = (test: (s: string) => boolean) => lines.findIndex((s) => !asksSomething(s) && test(s))
  const answer = first(answers)
  const specific = first((s) => answers(s) || quantities(s).length > 0)
  const start = (answer === 0 || specific === 0) && !PUTS_OFF.test(lines[0]!)
  return { answer: lines[answer] ?? null, specific: lines[specific] ?? null, start: start ? lines[0]! : null }
}

export type Form = {
  /** Subheadings, and how many hold at least half of the keyword's main words. */
  subheadings: number
  matching: number
  /** Words outside headings, and how many sit in a section of 300 words or fewer. */
  words: number
  inShortSections: number
  /** Sections over the limit, by heading. */
  long: string[]
  /** Sentences of four words or more, and how many make sense alone. */
  sentences: number
  alone: number
  /** The first few that do not. */
  leaning: string[]
}

export function readForm(keyword: string, blocks: Block[]): Form {
  const topic = [...new Set(contentStems(keyword))]
  const onTopic = (text: string) => {
    const has = new Set(contentStems(text))
    return topic.filter((w) => has.has(w)).length >= topic.length / 2
  }
  const subs = blocks.filter(isSub)
  const sections: { title: string; words: number }[] = []
  let loose = 0
  for (const b of blocks) {
    if (isSub(b)) sections.push({ title: b.text, words: 0 })
    else if (isHeading(b)) continue
    else if (sections.length) sections[sections.length - 1]!.words += wordsIn(b.text)
    else loose += wordsIn(b.text)
  }
  const lines = blocks.filter((b) => !isHeading(b)).flatMap((b) => splitSentences(b.text)).filter((s) => wordsIn(s) >= LINE_WORDS)
  const leaning = lines.filter((s) => wordsIn(s) > QUOTE_WORDS || POINTS_BACK.test(s) || asksSomething(s))
  const sum = (list: { words: number }[]) => list.reduce((n, s) => n + s.words, 0)
  return {
    subheadings: subs.length,
    matching: subs.filter((b) => onTopic(b.text)).length,
    words: loose + sum(sections),
    // Without two subheadings there are no sections to speak of.
    inShortSections: subs.length < 2 ? 0 : sum(sections.filter((s) => s.words <= SECTION_WORDS)),
    long: sections.filter((s) => s.words > SECTION_WORDS).map((s) => s.title),
    sentences: lines.length,
    alone: lines.length - leaning.length,
    leaning: leaning.slice(0, 3),
  }
}

export type Shares = { headings: number; sections: number; sentences: number }

/** Each quotable check's share of its marks, 0 to 1: part marks up to the full-marks share. */
export function marksOf(f: Form): Shares {
  const mark = (got: number, target: number) => Math.min(1, got / target)
  return {
    headings: mark(share(f.matching, f.subheadings), TARGETS.headings),
    sections: mark(share(f.inShortSections, f.words), TARGETS.sections),
    sentences: mark(share(f.alone, f.sentences), TARGETS.sentences),
  }
}
