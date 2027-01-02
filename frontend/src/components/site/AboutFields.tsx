// Which of Google's figures a link or a report is about (decisions 0232 and 0233).
import { useId, type ReactNode } from 'react'
import { Plus, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Input } from '@/components/ui/input'
import { daysFrom, RANGES } from '@/lib/days'
import { country, DEVICES } from '@/lib/performance'
import { daysName, MEASURES, TYPES, type Measure } from '@/lib/sites'
import type { About, SearchType } from '@/lib/types'
import { Pick } from './bits'

export type Kind = { id: SearchType; position: boolean; devices: boolean }
export type Offered = { types: Kind[]; countries: [string, string][] }

const ALL: Measure[] = ['clicks', 'impressions', 'ctr', 'position']
const COMPARE: [string, string][] = [['previous', 'Previous period'], ['last_year', 'Last year'], ['none', 'No comparison']]
const dated = (said: string) => { const days = daysFrom(said); return days ? daysName(days.start, days.end) : said }
export const flip = <T,>(list: T[], one: T) => (list.includes(one) ? list.filter((x) => x !== one) : [...list, one])

/** What to start from: one there is, or what is on screen. */
export const startOf = (offered: Offered, { left: _said, ...start }: Partial<About> & { left?: string }, was?: About | null): About => ({
  measures: ALL, range: '28', compare: 'previous', country: '', device: '', only: [], mark: true, ...start, ...was,
  type: was?.type ?? offered.types.find((t) => t.id === start.type)?.id ?? 'web',
})

export const kindOf = (offered: Offered, about: About) => offered.types.find((t) => t.id === about.type) ?? offered.types[0]!

/** Only what its kind of search has, in one order. */
export const tidy = (about: About, kind: Kind, queries: boolean): About => ({
  ...about, type: kind.id, device: kind.devices ? about.device : '',
  measures: ALL.filter((m) => about.measures.includes(m) && (m !== 'position' || kind.position)),
  only: about.only.filter((o) => queries || o.on === 'page'),
})

export const lacks = (about: About) => about.measures.length === 0 ? 'Choose at least one figure.' : about.only.some((o) => !o.value.trim()) ? 'Fill in the filter, or take it out.' : ''

type Props = { about: About; set: (next: Partial<About>) => void; offered: Offered; kind: Kind; queries: boolean; /** Filters on the screen it was started from that it can't keep to. */ left?: string; children?: ReactNode }

/** `children` goes under the dates. */
export function AboutFields({ about, set, offered, kind, queries, left, children }: Props) {
  const { measures, range, compare, country: place, device } = about
  const keeps = about.only.filter((o) => queries || o.on === 'page')
  const setOnly = (only: About['only']) => set({ only })
  return (
    <>
      <Part name="Figures">
        {ALL.filter((m) => m !== 'position' || kind.position).map((m) => <Tick key={m} on={measures.includes(m)} set={() => set({ measures: flip(measures, m) })}>{MEASURES[m]}</Tick>)}
      </Part>
      <fieldset className="grid gap-1.5">
        <legend className="mb-1.5 font-medium">Dates</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          <Pick label="Dates" value={range} set={(r) => set({ range: r })} options={[...(RANGES[range] ? [] : [[range, dated(range)] as [string, string]]), ...Object.entries(RANGES)]} />
          <Pick label="Compared with" value={compare} set={(c) => set({ compare: c })} options={[...(COMPARE.some(([c]) => c === compare) ? [] : [[compare, dated(compare)] as [string, string]]), ...COMPARE]} />
        </div>
        {children}
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 font-medium">Limit to</legend>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-2">
          <Pick label="Search type" value={kind.id} set={(t) => set({ type: t as SearchType })} options={offered.types.map((t): [string, string] => [t.id, TYPES[t.id].name])} />
          <Pick label="Country" value={place} set={(c) => set({ country: c })} options={[['', 'All countries'], ...(!place || offered.countries.some(([c]) => c === place) ? [] : [[place, 'Unknown'] as [string, string]]), ...offered.countries.map(([code, short]): [string, string] => [code, country(short)])]} />
          {kind.devices && <Pick label="Device" value={device} set={(d) => set({ device: d as About['device'] })} options={[['', 'All devices'], ...DEVICES]} />}
        </div>
        {keeps.length < about.only.length && <Notice tone="over">Google gives no queries for this kind of search, so your filters on queries can’t be kept.</Notice>}
        {left && <Notice tone="over">Not every filter on your screen can be kept here, so this shows more than you saw. Left out: {left}.</Notice>}
        {keeps.map((o, n) => {
          const put = (next: Partial<typeof o>) => setOnly(keeps.map((x, i) => (i === n ? { ...x, ...next } : x)))
          return (
            <div key={n} className="flex flex-wrap items-center gap-2">
              <Pick label={`Filter ${n + 1}: on`} value={o.on} set={(on) => put({ on: on as typeof o.on })} options={[...(queries ? [['query', 'Query'] as [string, string]] : []), ['page', 'URL']]} />
              <Pick label={`Filter ${n + 1}: how`} value={o.operator} set={(operator) => put({ operator: operator as typeof o.operator })} options={[['contains', 'contains'], ['not_contains', 'doesn’t contain']]} />
              <Input aria-label={`Filter ${n + 1}: text`} value={o.value} maxLength={200} onChange={(e) => put({ value: e.target.value })} className="h-8 min-w-[110px] flex-1 max-sm:h-10" />
              <button type="button" aria-label={`Remove filter ${n + 1}`} className="tool tool-touch flex-none" onClick={() => setOnly(keeps.filter((_, i) => i !== n))}><X aria-hidden className="size-4" /></button>
            </div>
          )
        })}
        {keeps.length < 10 && <button type="button" className="btn justify-self-start max-sm:h-10" onClick={() => setOnly([...keeps, { on: 'page', operator: 'contains', value: '' }])}><Plus aria-hidden className="size-3.5" />Add a filter</button>}
      </fieldset>
    </>
  )
}

export function Part({ name, children }: { name: string; children: ReactNode }) {
  return <fieldset><legend className="mb-1.5 font-medium">{name}</legend><div className="flex flex-wrap gap-x-4 gap-y-2">{children}</div></fieldset>
}

export function Tick({ on, set, children }: { on: boolean; set: (on: boolean) => void; children: ReactNode }) {
  const id = useId()
  return (
    <span className="flex items-center gap-2 max-sm:min-h-8">
      <input id={id} type="checkbox" className="size-4 flex-none accent-(--brand)" checked={on} onChange={(e) => set(e.target.checked)} />
      <label htmlFor={id}>{children}</label>
    </span>
  )
}
