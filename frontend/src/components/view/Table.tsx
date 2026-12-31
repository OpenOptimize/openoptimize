import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Change, Figure, Foot, SortBy } from '@/components/site/bits'
import { api } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { country, deviceName, LISTS, WIDTHS } from '@/lib/performance'
import { dayName, MEASURES, shortAddress, shown, valueOf, type Measure } from '@/lib/sites'
import type { PerformanceList, SharedTable } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Failed, Notes } from './bits'
import { whole, type Part } from './part'

type Sort = Measure | 'name'

/** A list of Google's figures. The rows lead to the public pages they are of, and nowhere else. */
export function Table({ view, id, from, dates }: Part) {
  const [params, change] = useAddress()
  const by = id as PerformanceList
  const words = by === 'queries' || by === 'pages'
  const list = useNarrow(720)
  const q = words ? (params.get('q') ?? '') : ''
  const [text, setText] = useState(q)
  const latest = useRef(change)
  latest.current = change
  useEffect(() => {
    if (text.trim() === q) return
    const wait = window.setTimeout(() => latest.current({ q: text.trim(), page: '' }), 300)
    return () => window.clearTimeout(wait)
  }, [text, q])
  const first = (s: Sort) => (s === 'position' || (s === 'name' && by !== 'dates') ? 'asc' : 'desc')
  const asked = params.get('sort') as Sort | null
  const sort: Sort = asked && (asked === 'name' || view.measures.includes(asked)) ? asked : by === 'dates' ? 'name' : view.measures[0]!
  const direction = params.get('direction') || first(sort)
  const query = new URLSearchParams(dates)
  if (q) query.set('q', q)
  query.set('sort', sort)
  query.set('direction', direction)
  if (params.get('page')) query.set('page', params.get('page')!)
  const { data, error, fresh, reload } = useLoad(() => api.get<SharedTable>(`${from}/screens/${id}?${query}`), [from, id, query.toString()])
  const titled = (row: SharedTable['rows'][number]) =>
    by === 'countries' ? country(row.title) : by === 'devices' ? deviceName(row.name) : by === 'dates' ? dayName(row.name, true) : by === 'pages' ? row.title || shortAddress(row.name, view.home) : row.name
  const name = (row: SharedTable['rows'][number]) => {
    const title = titled(row)
    if (by !== 'pages') return <span className="font-medium wrap-anywhere">{title}</span>
    const address = shortAddress(row.name, view.home)
    return (
      <a href={row.name} target="_blank" rel="noreferrer" title={row.name} className="group block min-w-0">
        <span className="block truncate font-medium group-hover:underline">{title}</span>
        {address !== title && <span className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
      </a>
    )
  }
  const sorter = (key: Sort, label: string, right = false) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key), page: '' })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {words && (
          <label className="search flex h-8 min-w-[150px] flex-1 items-center gap-2 rounded-lg border px-2.5 text-muted-foreground sm:max-w-[260px] max-sm:h-10 max-sm:basis-full">
            <Search aria-hidden className="size-3.5 flex-none" />
            <input value={text} maxLength={200} onChange={(e) => setText(e.target.value)} placeholder={by === 'pages' ? 'Search URLs' : 'Search queries'} aria-label={by === 'pages' ? 'Search URLs' : 'Search queries'} className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground" />
          </label>
        )}
        {list && <SortBy value={sort} set={(s) => change({ sort: s, direction: first(s as Sort), page: '' })} options={[...view.measures.map((m): [string, string] => [m, MEASURES[m]]), ['name', LISTS[by].one]]} />}
      </div>
      {error && data && <Notice tone="over">{error.message}</Notice>}
      <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
        {!data ? (error ? <Failed error={error} reload={reload} /> : <p className="py-10 text-muted-foreground">Loading…</p>)
          : data.absent ? <Notice>{data.notes.join(' ')}</Notice>
          : data.rows.length === 0 ? <Blank title={q ? `No ${by} match` : 'No figures for these dates'}>{q && <button className="btn" onClick={() => setText('')}>Clear</button>}</Blank>
          : list ? (
            <ul className="divide-y">
              {data.rows.map((row) => (
                <li key={row.name} className="py-3">
                  {name(row)}
                  <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                    {view.measures.map((m) => {
                      const [now, before] = [whole(row.now), whole(row.before)]
                      return <span key={m}>{MEASURES[m]} {shown(valueOf(now, m), m)} {before && <Change now={now} before={before} of={m} />}</span>
                    })}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <table className="-mx-3 w-[calc(100%+24px)] table-fixed text-left">
              <colgroup><col />{view.measures.map((m) => <col key={m} style={{ width: WIDTHS[m] }} />)}</colgroup>
              <thead className="h-9 text-[12.5px] text-muted-foreground"><tr>{sorter('name', LISTS[by].one)}{view.measures.map((m) => sorter(m, MEASURES[m], true))}</tr></thead>
              <tbody>
                {data.rows.map((row) => (
                  <tr key={row.name} className="align-top hover:bg-muted [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]">
                    <td className="px-3 py-2.5">{name(row)}</td>
                    {view.measures.map((m) => <td key={m} className="px-3 py-2.5 text-right tabular-nums"><Figure now={whole(row.now)} before={whole(row.before)} of={m} /></td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>
      {data && !data.absent && data.rows.length > 0 && <Notes notes={data.notes} />}
      {data && <div className="-mx-6 max-sm:-mx-4 [&>div]:border-t-0"><Foot total={data.total} page={data.page} size={data.page_size} set={(page) => change({ page: page > 1 ? String(page) : '' })} /></div>}
    </div>
  )
}
