// Filters for a list of pages: any number of them, all of which have to hold.
import { ListFilter, Plus, X } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'

export type Field = 'query' | 'address' | 'title' | 'keyword' | 'keyword_position' | 'step' | 'score' | 'score_state' | 'clicks' | 'clicks_change' | 'impressions' | 'ctr' | 'position' | 'queries'
export type Operator = 'contains' | 'not_contains' | 'is' | 'at_least' | 'at_most' | 'between'
export type Filter = { on: Field; operator: Operator; value: string; to: string }

/** What each is called, and whether it needs Search Console. */
const FIELDS: [Field, string, boolean][] = [
  ['query', 'Query', true], ['address', 'URL', false], ['title', 'Title', false], ['keyword', 'Target keyword', false], ['step', 'Next step', false],
  ['score', 'Content score', false], ['score_state', 'Scoring', false],
  ['clicks', 'Clicks', true], ['clicks_change', 'Change in clicks', true], ['impressions', 'Impressions', true],
  ['ctr', 'CTR %', true], ['position', 'Position', true], ['keyword_position', 'Keyword position', true], ['queries', 'Queries', true],
]
const WORDS: [Operator, string][] = [['contains', 'contains'], ['not_contains', 'doesn’t contain']]
const NUMBERS: [Operator, string][] = [['at_least', 'is at least'], ['at_most', 'is at most'], ['between', 'is between']]
/** Those with a few set answers. */
const CHOICES: Partial<Record<Field, [string, string][]>> = {
  step: [['optimise', 'Optimize'], ['continue', 'Continue']],
  score_state: [['none', 'Not scored'], ['old', 'Old keyword'], ['current', 'Up to date']],
}
const operators = (on: Field): [Operator, string][] => (CHOICES[on] ? [['is', 'is']] : on === 'query' || on === 'address' || on === 'title' || on === 'keyword' ? WORDS : NUMBERS)
const nameOf = (on: Field) => FIELDS.find(([f]) => f === on)![1]

export const make = (on: Field, operator = operators(on)[0]![0], value = CHOICES[on]?.[0]![0] ?? '', to = ''): Filter => ({ on, operator, value, to })
const number = (text: string) => text.trim() !== '' && Number.isFinite(Number(text))
/** Whether enough of it is filled in to use. */
export const ready = (f: Filter) => (operators(f.on) === NUMBERS ? number(f.value) && (f.operator !== 'between' || number(f.to)) : f.value.trim() !== '')

export function describe(f: Filter): string {
  const name = nameOf(f.on)
  const choice = CHOICES[f.on]
  if (choice) return `${name}: ${choice.find(([v]) => v === f.value)?.[1] ?? f.value}`
  if (f.operator === 'between') return `${name} ${f.value} to ${f.to}`
  return `${name} ${operators(f.on).find(([o]) => o === f.operator)![1].replace(/^is /, '')} ${f.value}`
}

/** From the address bar, where anyone can write anything. */
export function readFilters(text: string | null): Filter[] {
  try {
    const found: unknown = JSON.parse(text ?? '[]')
    if (!Array.isArray(found)) return []
    return found.flatMap((f: Partial<Filter> | null) => {
      const on = FIELDS.find(([name]) => name === f?.on)?.[0]
      const operator = on && operators(on).find(([o]) => o === f?.operator)?.[0]
      return on && operator ? [make(on, operator, String(f?.value ?? ''), String(f?.to ?? ''))] : []
    })
  } catch {
    return []
  }
}

const QUICK: [string, boolean, Filter][] = [
  ['Losing clicks', true, make('clicks_change', 'at_most', '-1')],
  ['Position 4 to 20', true, make('position', 'between', '4', '20')],
  ['Not started', false, make('step', 'is', 'optimise')],
  ['Score under 70', false, make('score', 'at_most', '69')],
  ['Not scored', false, make('score_state', 'is', 'none')],
  ['Old keyword', false, make('score_state', 'is', 'old')],
]
const same = (a: Filter, b: Filter) => describe(a) === describe(b)
const box = 'h-9 min-w-0 rounded-lg border bg-background px-2.5 text-foreground outline-none focus:ring-2 focus:ring-ring max-sm:h-10'

/** `list` keeps those half filled in. Only the ready ones are used. */
const PAGES: Field[] = FIELDS.map(([f]) => f).filter((f) => f !== 'query')
/** Those that narrow the list. One by a change needs fair dates to compare. */
const inUse = (list: Filter[], compared: boolean) => list.filter((f) => ready(f) && (compared || f.on !== 'clicks_change'))

export function Filters({ list, set, figures, compared, offer = PAGES }: { list: Filter[]; set: (list: Filter[]) => void; figures: boolean; compared: boolean; offer?: Field[] }) {
  const can = (on: Field, needs: boolean) => offer.includes(on) && (figures || !needs) && (compared || on !== 'clicks_change')
  const put = (n: number, next: Filter) => set(list.map((f, i) => (i === n ? next : f)))
  const used = inUse(list, compared).length
  return (
    <Popover>
      <PopoverTrigger render={<button className="btn max-sm:h-10" />}>
        <ListFilter className="size-3.5" />Filters{used > 0 && <span className="tabular-nums text-muted-foreground">{used}</span>}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[min(520px,calc(100vw-1.5rem))] gap-3 p-3 text-[13.5px]">
        <div className="flex flex-wrap gap-1.5">
          {QUICK.filter(([, needs, f]) => can(f.on, needs)).map(([label, , f]) => {
            const on = list.some((x) => same(x, f))
            return <button key={label} aria-pressed={on} className={`btn ${on ? 'bg-accent!' : ''}`} onClick={() => set(on ? list.filter((x) => !same(x, f)) : [...list.filter(ready), f])}>{label}</button>
          })}
        </div>
        {list.map((f, n) => (
          <div key={n} className="flex flex-wrap items-center gap-2" role="group" aria-label={`Filter ${n + 1}`}>
            <select aria-label="Filter by" className={`${box} w-[150px] pointer-coarse:w-[180px] max-sm:flex-[1_1_40%]`} value={f.on} onChange={(e) => put(n, make(e.target.value as Field))}>
              {FIELDS.filter(([on, , needs]) => on === f.on || can(on, needs)).map(([on, label]) => <option key={on} value={on}>{label}</option>)}
            </select>
            {CHOICES[f.on] ? (
              <select aria-label="Value" className={`${box} flex-1`} value={f.value} onChange={(e) => put(n, { ...f, value: e.target.value })}>
                {CHOICES[f.on]!.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
              </select>
            ) : (
              <>
                <select aria-label="Condition" className={`${box} w-[136px] pointer-coarse:w-[170px] max-sm:flex-[1_1_40%]`} value={f.operator} onChange={(e) => put(n, { ...f, operator: e.target.value as Operator })}>
                  {operators(f.on).map(([o, label]) => <option key={o} value={o}>{label}</option>)}
                </select>
                <span className="flex min-w-[150px] flex-1 items-center gap-2 max-sm:basis-[60%]">
                  <input aria-label="Value" autoFocus={!f.value} inputMode={operators(f.on) === NUMBERS ? 'decimal' : undefined} value={f.value} onChange={(e) => put(n, { ...f, value: e.target.value })} className={`${box} w-14 flex-1`} />
                  {f.operator === 'between' && <><span className="text-muted-foreground">to</span><input aria-label="Highest value" inputMode="decimal" value={f.to} onChange={(e) => put(n, { ...f, to: e.target.value })} className={`${box} w-14 flex-1`} /></>}
                </span>
              </>
            )}
            <button aria-label="Remove filter" className="tool tool-touch ml-auto flex-none" onClick={() => set(list.filter((_, i) => i !== n))}><X className="size-4" /></button>
          </div>
        ))}
        <div className="flex justify-between">
          <button className="btn" onClick={() => set([...list, make(offer[0]!)])}><Plus className="size-3.5" />Add filter</button>
          {list.length > 0 && <button className="btn" onClick={() => set([])}>Clear all</button>}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export function Chips({ list, set, compared = true }: { list: Filter[]; set: (list: Filter[]) => void; /** Without fair dates to compare, one by a change does nothing and isn't shown. */ compared?: boolean }) {
  const used = inUse(list, compared)
  if (used.length === 0) return null
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Filters in use">
      {used.map((f) => (
        <li key={describe(f)} className="flex items-center gap-1 rounded-lg bg-accent py-1 pl-2.5 pr-1 text-[12.5px]">
          {describe(f)}
          <button aria-label={`Remove filter: ${describe(f)}`} className="grid size-6 place-items-center rounded-md hover:bg-foreground/10 max-sm:size-8" onClick={() => set(list.filter((x) => x !== f))}><X className="size-3.5" /></button>
        </li>
      ))}
    </ul>
  )
}
