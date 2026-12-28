// The rows behind the All terms table: what each column shows, how it sorts and what Copy gives.
import type { Status, Term } from '@openoptimize/scorer'
import { rangeText, tierLabel, tiers, type ScoredTerm } from '@/components/Evidence'

export type Column = 'term' | 'group' | 'weight' | 'pages' | 'headings' | 'usual' | 'target' | 'yours' | 'status'
export type Direction = 'ascending' | 'descending'
export type Order = { by: Column; direction: Direction }

export const columns: { key: Column; label: string; numeric: boolean }[] = [
  { key: 'term', label: 'Term', numeric: false },
  { key: 'group', label: 'Group', numeric: false },
  { key: 'weight', label: 'Weight', numeric: true },
  { key: 'pages', label: 'Pages', numeric: true },
  { key: 'headings', label: 'In headings', numeric: true },
  { key: 'usual', label: 'Usual uses', numeric: true },
  { key: 'target', label: 'Target', numeric: true },
  { key: 'yours', label: 'Yours', numeric: true },
  { key: 'status', label: 'Status', numeric: false },
]

export const statusLabel: Record<Status, string> = { missing: 'Not used', low: 'Below target', ok: 'In range', over: 'Over target' }
const statuses: Status[] = ['missing', 'low', 'ok', 'over']

/** Halves go to the even number, as the builder rounds a target: 2.5 is 2 and 3.5 is 4. */
const halfEven = (n: number) => (n % 1 === 0.5 && Math.round(n) % 2 ? Math.floor(n) : Math.round(n))

/**
 * How often the pages that use a term use it, as counted: the target's own rule (lower quartile to
 * second highest page) before it is adjusted for page length. Null when no page uses it.
 */
export function usualUses(uses: number[]): { min: number; max: number } | null {
  const used = uses.filter((n) => n > 0).sort((a, b) => a - b)
  if (!used.length) return null
  const at = (used.length - 1) * 0.25
  const low = used[Math.floor(at)]!
  const min = halfEven(low + (used[Math.ceil(at)]! - low) * (at - Math.floor(at)))
  // With only one or two pages there is no outlier to set aside, so the range runs up to the highest.
  return { min, max: Math.max(min, used.length >= 3 ? used.at(-2)! : used.at(-1)!) }
}

/** What a cell reads as, on screen and in a copy. */
export function cell(t: ScoredTerm, column: Column): string {
  switch (column) {
    case 'term': return t.term
    case 'group': return tierLabel[t.tier]
    case 'weight': return t.weight.toFixed(1)
    case 'pages': return String(t.usedBy)
    case 'headings': return String(t.inHeadings)
    case 'usual': {
      const usual = usualUses(t.uses)
      return usual ? rangeText(usual) : '–'
    }
    case 'target': return rangeText(t)
    case 'yours': return String(t.count)
    case 'status': return statusLabel[t.status]
  }
}

/** Numbers to compare a column by, the first that differs deciding. */
function rank(t: ScoredTerm, column: Column): number[] {
  switch (column) {
    case 'term': return []
    case 'group': return [tiers.indexOf(t.tier)]
    case 'weight': return [t.weight]
    case 'pages': return [t.usedBy]
    case 'headings': return [t.inHeadings]
    case 'usual': {
      const usual = usualUses(t.uses)
      return usual ? [usual.min, usual.max] : [0, 0]
    }
    case 'target': return [t.min, t.max]
    case 'yours': return [t.count]
    case 'status': return [statuses.indexOf(t.status)]
  }
}

/** The terms in order. Rows that tie keep the brief's own order, best first, whichever way the column runs. */
export function sorted(terms: ScoredTerm[], { by, direction }: Order): ScoredTerm[] {
  const way = direction === 'ascending' ? 1 : -1
  return [...terms].sort((a, b) => {
    if (by === 'term') return way * a.term.localeCompare(b.term, 'en')
    const [x, y] = [rank(a, by), rank(b, by)]
    const at = x.findIndex((n, i) => n !== y[i])
    return at < 0 ? 0 : way * (x[at]! - y[at]!)
  })
}

/** Numbers start from the highest and words from the first, which is what each is sorted for. */
export const firstDirection = (column: Column): Direction => (columns.find((c) => c.key === column)?.numeric ? 'descending' : 'ascending')

const plain = (text: string) => text.toLowerCase().replace(/\s+/g, ' ').trim()

/** Whether a search finds the term, by its name or a spelling that counts as it. */
export const finds = (t: Pick<Term, 'term' | 'variants'>, search: string) => [t.term, ...t.variants].some((v) => plain(v).includes(plain(search)))

/** The spelling a search found, when it is not in the term's own name. */
export const foundAs = (t: Pick<Term, 'term' | 'variants'>, search: string) =>
  plain(search) && !plain(t.term).includes(plain(search)) ? t.variants.find((v) => plain(v).includes(plain(search))) : undefined

/** Rows as tab-separated text. A term can be anything a person typed, so one that a spreadsheet would run as a formula is kept as text. */
export const tsv = (rows: string[][]) =>
  rows.map((row) => row.map((value) => value.replace(/[\t\r\n]+/g, ' ').replace(/^(?=[=+\-@])/, "'")).join('\t')).join('\n')

export const termsTsv = (terms: ScoredTerm[]) => tsv([columns.map((c) => c.label), ...terms.map((t) => columns.map((c) => cell(t, c.key)))])
