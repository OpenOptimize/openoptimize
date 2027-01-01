// Conditions joined by and or or, the same on every screen of a site (docs/decisions/0160). The server
// judges them. Here they are only written, read and named.
export type Field = 'query' | 'query_is' | 'query_words' | 'branded' | 'query_group' | 'address' | 'page_group' | 'tag' | 'title' | 'keyword' | 'country' | 'device' | 'step' | 'score' | 'score_state'
  | 'clicks' | 'clicks_change' | 'impressions' | 'impressions_change' | 'ctr' | 'position' | 'position_change' | 'keyword_position' | 'queries'
export type Operator = 'contains' | 'not_contains' | 'starts_with' | 'not_starts_with' | 'ends_with' | 'not_ends_with' | 'is' | 'is_not' | 'in' | 'not_in' | 'matches' | 'not_matches'
  | 'at_least' | 'at_most' | 'between'
export type Filter = { on: Field; operator: Operator; value: string; to: string }
export type Group = { join: 'all' | 'any'; items: Item[] }
export type Item = Filter | Group
export type Choice = [value: string, label: string]

/** What each is called, and whether it needs Search Console. */
export const FIELDS: [Field, string, boolean][] = [
  ['query', 'Query', true], ['query_is', 'Kind of query', true], ['query_words', 'Words in the query', true], ['branded', 'Branded', true], ['query_group', 'Keyword group', true],
  ['address', 'URL', false], ['page_group', 'Page group', false], ['tag', 'Brief tag', false], ['title', 'Title', false], ['keyword', 'Target keyword', false], ['country', 'Country', true], ['device', 'Device', true],
  ['step', 'Next step', false], ['score', 'Content score', false], ['score_state', 'Scoring', false],
  ['clicks', 'Clicks', true], ['clicks_change', 'Change in clicks', true], ['impressions', 'Impressions', true], ['impressions_change', 'Change in impressions', true],
  ['ctr', 'CTR %', true], ['position', 'Position', true], ['position_change', 'Change in position', true], ['keyword_position', 'Keyword position', true], ['queries', 'Queries', true],
]
const TEXTS: Field[] = ['query', 'address', 'title', 'keyword']
const WORDS: [Operator, string][] = [
  ['contains', 'contains'], ['not_contains', 'doesn’t contain'], ['starts_with', 'starts with'], ['not_starts_with', 'doesn’t start with'], ['ends_with', 'ends with'], ['not_ends_with', 'doesn’t end with'],
  ['is', 'is exactly'], ['is_not', 'isn’t'], ['in', 'is in a list'], ['not_in', 'isn’t in a list'], ['matches', 'matches regex'], ['not_matches', 'doesn’t match regex'],
]
const NUMBERS: [Operator, string][] = [['at_least', 'is at least'], ['at_most', 'is at most'], ['between', 'is between']]
const EITHER: [Operator, string][] = [['is', 'is'], ['is_not', 'isn’t']]
/** Answers that are the site's own, so they are given and not listed here. */
export type Given = Partial<Record<Field, Choice[]>>
const GIVEN: Field[] = ['country', 'query_group', 'page_group', 'tag']
/** Those with a few set answers. */
const CHOICES: Partial<Record<Field, Choice[]>> = {
  query_is: [['question', 'Question'], ['buying', 'Buying words'], ['comparison', 'Comparison'], ['near_me', 'Near me']],
  branded: [['yes', 'Yes'], ['no', 'No']],
  device: [['desktop', 'Desktop'], ['mobile', 'Mobile'], ['tablet', 'Tablet']],
  step: [['optimise', 'Optimize'], ['continue', 'Continue']],
  score_state: [['none', 'Not scored'], ['old', 'Old keyword'], ['current', 'Up to date']],
}
const FIGURES: Field[] = ['clicks', 'clicks_change', 'impressions', 'impressions_change', 'ctr', 'position', 'position_change']

/** In place of a group: every one that is a priority. */
export const PRIORITY = 'priority'

export const NONE: Group = { join: 'all', items: [] }
export const isGroup = (item: Item): item is Group => 'items' in item
export const isList = (f: Filter) => f.operator === 'in' || f.operator === 'not_in'
export const isNumber = (on: Field) => operators(on) === NUMBERS
export const nameOf = (on: Field) => FIELDS.find(([f]) => f === on)![1]
export const choices = (on: Field, given: Given = {}): Choice[] | undefined => given[on] ?? CHOICES[on] ?? (GIVEN.includes(on) ? [] : undefined)
export const operators = (on: Field): [Operator, string][] => (GIVEN.includes(on) || CHOICES[on] ? EITHER : TEXTS.includes(on) ? WORDS : NUMBERS)
export const lines = (text: string) => [...new Set(text.split('\n').map((l) => l.trim()).filter(Boolean))]

export function make(on: Field, operator = operators(on)[0]![0], value = CHOICES[on]?.[0]![0] ?? '', to = ''): Filter {
  return { on, operator, value, to }
}

const number = (text: string) => text.trim() !== '' && Number.isFinite(Number(text))
/** Whether enough of it is filled in to use. */
export const ready = (f: Filter) => (isNumber(f.on) ? number(f.value) && (f.operator !== 'between' || number(f.to)) : f.value.trim() !== '')
const byChange = (f: Filter) => f.on.endsWith('_change')

export const every = (group: Group): Filter[] => group.items.flatMap((item) => (isGroup(item) ? every(item) : [item]))
/** Those that narrow anything: filled in and, without fair dates to compare, not by a change. */
export function used(group: Group, compared = true): Group {
  const items = group.items.flatMap((item): Item[] => {
    if (!isGroup(item)) return ready(item) && (compared || !byChange(item)) ? [item] : []
    const inside = used(item, compared)
    return inside.items.length ? [inside] : []
  })
  return { join: group.join, items }
}
/** Whether any of them picks rows of a list by their figures, which a chart can't follow. */
export const byFigures = (group: Group) => every(used(group)).some((f) => FIGURES.includes(f.on))

/** The same said with no more groups than it needs, as the server does before it tells them apart. */
function simple(group: Group): Group {
  const items = group.items.flatMap((item): Item[] => {
    if (!isGroup(item)) return [item]
    const inside = simple(item)
    return inside.items.length < 2 || inside.join === group.join ? inside.items : [inside]
  })
  const [only] = items
  if (only && items.length === 1) return isGroup(only) ? only : { join: 'all', items }
  return { join: group.join, items }
}

/** What a chart follows of them. The server leaves out any with a condition on figures in it, and all of "any of these" with one (decision 0160). */
export function ofChart(group: Group): Group {
  const { join, items } = simple(group)
  const figures = (item: Item) => every({ join: 'all', items: [item] }).some((f) => FIGURES.includes(f.on))
  return join === 'any' && items.some(figures) ? NONE : { join, items: items.filter((item) => !figures(item)) }
}

/** One that isn't among the answers. An id says nothing to anyone. */
const unnamed = ({ on, value }: Filter, given: Given) => (on === 'country' || !GIVEN.includes(on) ? value : given[on] ? 'deleted' : '…')
export function describe(item: Item, given: Given = {}): string {
  if (isGroup(item)) return item.items.map((each) => (isGroup(each) ? `(${describe(each, given)})` : describe(each, given))).join(item.join === 'any' ? ' or ' : ' and ')
  const name = nameOf(item.on)
  const choice = choices(item.on, given)
  if (choice) return `${name}${item.operator === 'is_not' ? ' isn’t' : ':'} ${choice.find(([v]) => v === item.value)?.[1] ?? unnamed(item, given)}`
  if (item.operator === 'between') return `${name} ${item.value} to ${item.to}`
  const said = operators(item.on).find(([o]) => o === item.operator)![1]
  if (isList(item)) {
    const count = lines(item.value).length
    return `${name} ${said.replace('a list', `a list of ${count}`)}`
  }
  return `${name} ${isNumber(item.on) ? said.replace(/^is /, '') : said} ${item.value}`
}
export const same = (a: Item, b: Item) => !isGroup(a) && !isGroup(b) && a.on === b.on && a.operator === b.operator && a.value === b.value && a.to === b.to

// --- in the address -----------------------------------------------------------------------

const written = (item: Item): unknown => {
  if (isGroup(item)) return { [item.join]: item.items.map(written) }
  return isList(item) ? { on: item.on, operator: item.operator, values: lines(item.value) } : item
}
/** Empty with nothing to use, so the address stays short. */
export function write(group: Group): string {
  const { join, items } = used(group)
  if (items.length === 0) return ''
  return JSON.stringify(join === 'all' ? items.map(written) : { any: items.map(written) })
}

/** A server takes an address of about 4,000 characters, and the rest of it needs room too. Longer ones are
 * kept there, and the address names them. */
export const tooLong = (text: string) => new URLSearchParams({ filters: text }).toString().length > 3000
export const KEPT = 'kept:'
/** Whether the two ask for the same, however they are written. */
export const alike = (a: string, b: string) => write(read(a)) === write(read(b))

/** From the address bar, where anyone can write anything. What can't be read is left out. `name` is the
 * field older addresses called that. */
export function read(text: string | null, name?: Field): Group {
  try {
    return group(JSON.parse(text || '[]', (key, value: unknown) => (key === 'on' && value === 'name' && name ? name : value)), 0) ?? NONE
  } catch {
    return NONE
  }
}
/** Whether all of what was saved can be read here, so that none of it is quietly dropped. */
export function whole(text: string): boolean {
  const count = (found: unknown): number => (typeof found !== 'object' || found === null ? 0 : 'on' in found ? 1 : Object.values(found).reduce((n: number, x) => n + count(x), 0))
  try {
    return count(JSON.parse(text)) === every(read(text)).length
  } catch {
    return false
  }
}
function group(found: unknown, depth: number): Group | null {
  if (Array.isArray(found)) return { join: 'all', items: found.flatMap((item) => one(item, depth)) }
  if (typeof found !== 'object' || found === null) return null
  const [join, items] = Object.entries(found)[0] ?? []
  return (join === 'all' || join === 'any') && Array.isArray(items) ? { join, items: items.flatMap((item) => one(item, depth)) } : null
}
function one(found: unknown, depth: number): Item[] {
  if (typeof found !== 'object' || found === null) return []
  if ('on' in found) {
    const f = found as Record<string, unknown>
    const on = FIELDS.find(([name]) => name === f.on)?.[0]
    const operator = on && operatorFor(on, f.operator)
    if (!on || !operator) return []
    const value = Array.isArray(f.values) ? f.values.map(String).join('\n') : String(f.value ?? '')
    return [{ on, operator, value, to: String(f.to ?? '') }]
  }
  const inside = depth === 0 ? group(found, depth + 1) : null
  return inside?.items.length ? [inside] : []
}
const operatorFor = (on: Field, operator: unknown) => operators(on).find(([o]) => o === operator)?.[0]

// --- one press ----------------------------------------------------------------------------

/** Each with whether it needs Search Console, and what to say of it. */
const LISTED = 'Told by a fixed list of English words'
export const QUICK: { label: string; needs: boolean; filter: Filter; title?: string }[] = [
  { label: 'Questions', needs: true, filter: make('query_is', 'is', 'question'), title: LISTED },
  { label: 'Long searches', needs: true, filter: make('query_words', 'at_least', '5'), title: 'Five words or more' },
  { label: 'Buying words', needs: true, filter: make('query_is', 'is', 'buying'), title: LISTED },
  { label: 'Comparisons', needs: true, filter: make('query_is', 'is', 'comparison'), title: LISTED },
  { label: 'Near me', needs: true, filter: make('query_is', 'is', 'near_me'), title: LISTED },
  { label: 'Branded', needs: true, filter: make('branded', 'is', 'yes'), title: 'With one of this site’s brand words' },
  { label: 'Not branded', needs: true, filter: make('branded', 'is', 'no'), title: 'With none of this site’s brand words' },
  { label: 'Priority searches', needs: true, filter: make('query_group', 'is', PRIORITY), title: 'In a keyword group marked as a priority' },
  { label: 'Priority pages', needs: false, filter: make('page_group', 'is', PRIORITY), title: 'In a page group marked as a priority' },
  { label: 'Losing clicks', needs: true, filter: make('clicks_change', 'at_most', '-1') },
  { label: 'Gaining clicks', needs: true, filter: make('clicks_change', 'at_least', '1') },
  { label: 'Top 3', needs: true, filter: make('position', 'at_most', '3') },
  { label: 'Position 4 to 20', needs: true, filter: make('position', 'between', '4', '20') },
  { label: 'No clicks', needs: true, filter: make('clicks', 'at_most', '0') },
  { label: 'Not started', needs: false, filter: make('step', 'is', 'optimise') },
  { label: 'Score under 70', needs: false, filter: make('score', 'at_most', '69') },
  { label: 'Not scored', needs: false, filter: make('score_state', 'is', 'none') },
  { label: 'Old keyword', needs: false, filter: make('score_state', 'is', 'old') },
]
