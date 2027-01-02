import { useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Plus, Star } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Change, Figure, primary, SiteHead, SortBy, Uneven } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { givenBy } from '@/components/site/filters'
import { blank, GroupDialog, type Draft } from '@/components/site/GroupDialog'
import { GroupPanel } from '@/components/site/GroupPanel'
import { GroupSuggestions } from '@/components/site/GroupSuggestions'
import { SearchStatus } from '@/components/site/SearchStatus'
import { WithSite } from '@/components/site/WithSite'
import { api, ApiError } from '@/lib/api'
import { useAddress, useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, MEASURES, moved, plural, shown, valueOf, type Measure } from '@/lib/sites'
import type { GroupFigures, GroupKind, Site, SiteGroup, SiteGroupDetail, SiteGroups } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { evenly } from '@/lib/days'

type Row = SiteGroup & Omit<GroupFigures['rows'][number], 'id'>
type Sort = 'name' | 'count' | Measure
const SHOWN: [Measure, number][] = [['clicks', 96], ['impressions', 120], ['ctr', 88], ['position', 96]]
const first = (sort: Sort) => (sort === 'name' || sort === 'position' ? 'asc' : 'desc')

export function Groups() {
  return <WithSite>{(site) => <Lists key={site.id} site={site} />}</WithSite>
}

function Lists({ site }: { site: Site }) {
  const can = useCan()
  const [params, change] = useAddress()
  const get = (key: string) => params.get(key) ?? ''
  // What people searched for is only for owners and admins, like every figure from Search Console.
  const manages = can('manage')
  const kind: GroupKind = get('kind') === 'query' && manages ? 'query' : 'page'
  const page = kind === 'page'
  const makes = can(page ? 'change' : 'manage')
  const [editing, setEditing] = useState<Draft | null>(null)
  const [problem, setProblem] = useState('')
  const [suggesting, setSuggesting] = useState(false)
  const [edits, setEdits] = useState(0)
  const dates: Record<string, string> = {}
  for (const key of ['range', 'compare']) if (get(key)) dates[key] = get(key)
  const asked = new URLSearchParams({ ...dates, kind }).toString()
  const names = useLoad(() => api.get<SiteGroups>(`/sites/${site.id}/groups`), [site.id])
  const [moving, setMoving] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => api.get<GroupFigures>(`/sites/${site.id}/groups/figures?${asked}`).then((said) => ({ ...said, kind })), [asked], moving ? 10_000 : null)
  const search = data?.search ?? null
  const importing = search?.importing ?? false
  if (importing !== moving) setMoving(importing)

  const list = useNarrow(1000)
  const over = useNarrow(1280)
  const figures = data?.kind === kind && !!search?.period
  const known = new Map(data?.kind === kind ? data.rows.map((r) => [r.id, r]) : [])
  const none = { count: null, now: null, before: null, problem: '' }
  const sort = (get('sort') || '') as Sort | ''
  const direction = get('direction') || (sort ? first(sort) : '')
  const value = (row: Row) => (sort === 'name' ? row.name.toLowerCase() : sort === 'count' ? row.count : sort && row.now ? valueOf(row.now, sort) : null)
  const all = (names.data?.groups ?? []).filter((g) => g.kind === kind)
  const rows: Row[] = all.map((g) => ({ ...none, ...known.get(g.id), ...g }))
  // Those without a figure come last either way.
  if (sort) rows.sort((a, b) => {
    const [x, y] = [value(a), value(b)]
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1
    return (x < y ? -1 : x > y ? 1 : 0) * (direction === 'asc' ? 1 : -1)
  })
  const open = rows.find((r) => r.id === get('open') && !r.problem)
  const beside = !!open && !over
  const columns = figures ? SHOWN.filter(([m]) => !beside || m === 'clicks' || m === 'position') : []
  const opener = useRef<HTMLElement | null>(null)
  const close = () => {
    change({ open: '' })
    requestAnimationFrame(() => opener.current?.focus())
  }
  // Goes up with each one opened, so that a slow answer never lands in another group's form.
  const turn = useRef(0)
  const look = (draft: Draft | null) => {
    turn.current++
    setEditing(draft)
  }
  const edit = async (id: string) => {
    setProblem('')
    const now = ++turn.current
    try {
      const found = await api.get<SiteGroupDetail>(`/sites/${site.id}/groups/${id}`)
      if (turn.current === now) setEditing(found)
    } catch (e) {
      if (turn.current !== now) return
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
  }
  const what = (n: number) => (page ? plural(n, 'page') : plural(n, 'search', 'searches'))
  const main = (row: Row) => (
    <>
      <span className="flex min-w-0 items-center gap-1.5">
        {row.priority && <Star aria-label="Priority" className="size-3.5 flex-none fill-current text-muted-foreground" />}
        {row.problem ? <span className="truncate font-medium">{row.name}</span>
          : <button className="min-w-0 truncate text-left font-medium hover:underline" title={row.name} onClick={(e) => { opener.current = e.currentTarget; change({ open: row.id }) }}>{row.name}</button>}
      </span>
      {row.problem && <span className="mt-0.5 flex flex-wrap items-center gap-2 text-[12.5px] text-over">{row.problem.replace(/ Remove the filter that uses it\.$/, '')}{row.can_change && <button className="btn" onClick={() => void edit(row.id)}>Edit</button>}</span>}
    </>
  )
  const sorter = (key: Sort, label: string, right = false, title?: string) => (
    <th key={key} scope="col" aria-sort={sort === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none'} className={`px-3 py-2 font-medium ${right ? 'text-right' : ''}`}>
      <button title={title} className={`inline-flex items-center gap-1 whitespace-nowrap hover:text-foreground ${sort === key ? 'text-foreground' : ''}`} onClick={() => change({ sort: key, direction: sort === key ? (direction === 'asc' ? 'desc' : 'asc') : first(key) })}>
        {label}{sort === key && (direction === 'asc' ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" />)}
      </button>
    </th>
  )
  const total = page ? 'Pages' : 'Searches'
  const rising = rows.filter((r) => r.now && r.before && (moved(r.now, r.before, 'clicks')?.better ?? null) === true).length
  const falling = rows.filter((r) => r.now && r.before && (moved(r.now, r.before, 'clicks')?.better ?? null) === false).length
  const wrong = names.error ?? error

  return (
    <Uneven value={!!search?.before && !evenly(search)}><div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Groups">
        {search && <Dates search={search} asked={params} change={(next) => change({ ...next, open: '' })} />}
        {makes && all.length > 0 && <button className="btn max-sm:h-10" aria-pressed={suggesting} onClick={() => setSuggesting(!suggesting)}>Suggestions</button>}
        {makes && all.length > 0 && <button className={primary} onClick={() => look(blank(kind))}><Plus className="size-3.5" />New group</button>}
      </SiteHead>
      <div className="flex min-h-0 flex-1">
        <div className="@container min-w-0 flex-1 overflow-auto">
          <div className="sticky left-0 space-y-3 px-6 pb-4 max-sm:px-4">
            {search && search.state !== 'connect' && <SearchStatus search={search} />}
            {problem && <Notice tone="over">{problem}</Notice>}
            {wrong && names.data && <Notice tone="over">{wrong.message}</Notice>}
            {(manages || (list && figures)) && (
              <div className="flex flex-wrap items-center gap-2">
                {manages && <span role="group" aria-label="Kind" className="seg">{([['page', 'Page groups'], ['query', 'Keyword groups']] as const).map(([k, label]) => <button key={k} aria-pressed={kind === k} className="max-sm:h-9!" onClick={() => change({ kind: k === 'page' ? '' : k, open: '' })}>{label}</button>)}</span>}
                {list && figures && rows.length > 1 && <SortBy value={sort} set={(s) => change({ sort: s, direction: s ? first(s as Sort) : '' })} options={[['', 'Priority'], ['name', 'Name'], ['count', total], ...SHOWN.map(([m]): [string, string] => [m, MEASURES[m]])]} />}
              </div>
            )}
            {figures && rows.length > 0 && (rising > 0 || falling > 0) && evenly(search) && <p className="tabular-nums text-muted-foreground">{count(rising)} rising and {count(falling)} falling by clicks.</p>}
            {figures && !page && rows.length > 0 && <p className="text-[12.5px] text-muted-foreground">Only searches Google names are counted.</p>}
            {data && figures && rows.length > 0 && data.missing === 0 && data.missing_before > 0 && <p className="text-[12.5px] text-muted-foreground">Not compared, because {plural(data.missing_before, 'day')} of the dates before {data.missing_before === 1 ? 'is' : 'are'} missing.</p>}
            {data && data.missing > 0 && figures && rows.length > 0 && <p className="text-[12.5px] text-muted-foreground">{plural(data.missing, 'day')} of these dates {data.missing === 1 ? 'is' : 'are'} missing.</p>}
            {suggesting && makes && all.length > 0 && <GroupSuggestions site={site} kind={kind} made={edits} unknown={data?.kind === kind && !search?.period} look={look} />}
          </div>
          {!names.data ? (
            wrong ? <Blank title="This didn’t load"><p className="text-muted-foreground">{wrong.message}</p><button className="btn" onClick={() => { void names.reload(); void reload() }}>Try again</button></Blank>
              : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
          ) : rows.length === 0 ? (
            <>
            <Blank title={page ? 'No page groups yet' : 'No keyword groups yet'}>
              <p className="max-w-[420px] text-muted-foreground">{page ? 'Follow a folder, a tag or any set of pages together.' : 'Follow searches about the same thing together.'}</p>
              {makes && <button className={primary} onClick={() => look(blank(kind))}><Plus className="size-3.5" />New group</button>}
            </Blank>
            {makes && <div className="mx-auto max-w-[720px] px-6 pb-6 max-sm:px-4"><GroupSuggestions unasked site={site} kind={kind} made={edits} unknown={data?.kind === kind && !search?.period} look={look} /></div>}
            </>
          ) : (
            <div className={fresh && data?.kind === kind ? '' : 'opacity-60'} aria-busy={!fresh}>
              {list ? (
                <ul className="divide-y">
                  {rows.map((row) => (
                    <li key={row.id} className="px-6 py-3 max-sm:px-4">
                      {main(row)}
                      {!row.problem && (
                        <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                          {row.count !== null && <span>{what(row.count)}</span>}
                          {row.now && <>
                            <span>{plural(row.now.clicks, 'click')} {row.before && <Change now={row.now} before={row.before} of="clicks" />}</span>
                            <span>{plural(row.now.impressions, 'impression')}</span>
                            {row.now.ctr !== null && <span>{shown(valueOf(row.now, 'ctr'), 'ctr')} CTR</span>}
                            {row.now.position !== null && <span>position {shown(row.now.position, 'position')}</span>}
                          </>}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="px-3 pb-4">
                  <table className="w-full table-fixed text-left" style={{ minWidth: 330 + columns.reduce((n, [, width]) => n + width, 0) }}>
                    <colgroup><col /><col style={{ width: 96 }} />{columns.map(([m, width]) => <col key={m} style={{ width }} />)}</colgroup>
                    <thead className="sticky top-0 z-20 h-9 bg-panel text-[12.5px] text-muted-foreground">
                      <tr>{sorter('name', 'Group')}{sorter('count', total, true, page && figures ? 'Those listed under Pages. Figures also count addresses Google has that aren’t listed there.' : undefined)}{columns.map(([m]) => sorter(m, MEASURES[m], true))}</tr>
                    </thead>
                    <tbody>
                      {rows.map((row) => (
                        <tr key={row.id} className={`align-top [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px] ${row === open ? 'bg-muted' : 'hover:bg-muted'}`}>
                          <td className="px-3 py-2.5">{main(row)}</td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{row.count === null ? '–' : count(row.count)}</td>
                          {columns.map(([m]) => <td key={m} className="px-3 py-2.5 text-right tabular-nums">{row.now ? <Figure now={row.now} before={row.before} of={m} /> : '–'}</td>)}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
        {open && <GroupPanel key={open.id} site={site} group={open} search={search} dates={dates} over={over} round={JSON.stringify([edits, open.count, open.now, open.before])} compared={!!open.before} onEdit={() => void edit(open.id)} close={close} />}
      </div>
      {editing && names.data && <GroupDialog key={editing.id ?? 'new'} site={site} start={editing} given={givenBy(names.data)} close={() => look(null)} saved={() => { setEdits((n) => n + 1); void names.reload(); void reload() }} />}
    </div></Uneven>
  )
}
