// Briefs shaped for the panel's tests: with target keywords kept as terms, and with Google's language data.
import type { Brief } from '../../packages/scorer/src/index.ts'
import type { Entity, SavedEntity } from '../src/lib/entities.ts'

/** The brief with its keyword as a term, and each "also cover" keyword found by its own search. */
export function withKeywords(b: Brief, ...also: string[]): Brief {
  const term = (text: string, added?: boolean) => ({ ...b.terms[0]!, id: text.replace(/\W+/g, '-'), term: text, variants: [text], tier: 'essential' as const, ...(added ? { added } : {}) })
  return {
    ...b,
    builder: '0.9.0',
    also,
    terms: [term(b.keyword), ...also.map((k) => term(k, true)), ...b.terms],
    checks: [...b.checks, { id: 'intro', kind: 'keyword_in_intro' }],
    competitors: b.competitors.map((c, i) => ({ ...c, keyword: also.length && i === b.competitors.length - 1 ? also[0]! : b.keyword })),
  }
}

type Made = Omit<Entity, 'average' | 'id'>

/** A made-up entity as the builder saves it. */
export const saved = ({ salience, ...e }: Made, n: number): SavedEntity => ({
  ...e,
  id: `g${n}`,
  salience: salience.reduce((a, b) => a + b, 0) / salience.length,
  pages: salience.flatMap((s, page) => (s > 0 ? [{ page, salience: s, mentions: 1 }] : [])),
})

/** What Google left out of the terms, with the reason for each. */
export const LEFT_OUT: Made[] = [
  { name: 'roof', type: 'OTHER', salience: [0.04, 0.02, 0.01], out: 'common' },
  { name: 'gutter cleaning service', type: 'OTHER', salience: [0.01, 0.005, 0.02], out: 'repeat' },
  { name: 'Sydney', type: 'LOCATION', salience: [0.01, 0.01, 0.01], wikipedia: 'https://en.wikipedia.org/wiki/Sydney', out: 'place' },
]

/** The brief with Google's data: every second term is one Google also recognises, and three words were left out. */
export function withGoogle(b: Brief): Brief {
  const own = b.terms.filter((t) => /^term-\d+$/.test(t.id))
  const entities: Made[] = [
    ...own.filter((_, i) => i % 2 === 0).map((t, i): Made => ({
      name: t.term,
      type: i % 5 === 0 ? 'CONSUMER_GOOD' : 'OTHER',
      salience: [0.06 / (i + 1), i % 3 === 0 ? 0 : 0.02, 0.004],
      term: t.id,
      ...(i === 0 ? { wikipedia: 'https://en.wikipedia.org/wiki/Rain_gutter' } : {}),
    })),
    ...LEFT_OUT,
  ]
  return { ...b, google: { entities: entities.map(saved), unlisted: 212 } } as Brief
}
