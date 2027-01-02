// Filters for any list of a site: conditions joined by and or or, kept in the page's address. A screen
// says which it can use, with `offer`.
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { ListFilter, Plus, Users, X } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api, ApiError } from '@/lib/api'
import { alike, choices, describe, every, FIELDS, isGroup, isList, isNumber, KEPT, lines, make, NONE, operators, QUICK, read, ready, PRIORITY, same, tooLong, used, whole, write, type Choice, type Field, type Filter, type Given, type Group, type Item, type Operator } from '@/lib/filters'
import { useCan } from '@/lib/session'
import type { SavedFilter, SiteGroups } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

/** What a server takes at once, less a little for the rest of the request. */
const SENT_MOST = 2_600_000
const inBar = () => new URLSearchParams(window.location.search).get('filters') ?? ''

/** The filters in the address. Those half filled in are kept here, and only the ready ones reach it. Ones too
 * long for it are kept on the server, and the address names them. `asked` is what to ask the server for: only
 * what is shown here. `called` is the field older addresses called a name, when the screen opened. */
export function useFilters(site: string, params: URLSearchParams, change: (next: Record<string, string>) => void, called?: Field) {
  const inAddress = params.get('filters') ?? ''
  const [name] = useState(called)
  const [group, setGroup] = useState<Group>(() => read(inAddress, name))
  const [problem, setProblem] = useState('')
  // The saved one these came from, so that a change to them can be saved over it.
  const [chosen, setChosen] = useState('')
  const [tries, setTries] = useState(0)
  // Until the server has kept a long one, or given it back.
  const [waiting, setWaiting] = useState(inAddress.startsWith(KEPT))
  const changing = useRef(change)
  changing.current = change
  // What was last written here. Anything else that turns up in the address is from a link. A kept one is
  // fetched even when the screen opens on it.
  const mine = useRef(inAddress.startsWith(KEPT) ? '' : inAddress)
  const timer = useRef(0)
  // Goes up with each change, so an answer about an earlier one is let go.
  const turn = useRef(0)
  // An answer that comes after leaving would end up in the next screen's address.
  const here = useRef(true)
  useEffect(() => {
    here.current = true
    return () => {
      here.current = false
      window.clearTimeout(timer.current)
    }
  }, [])
  useEffect(() => {
    // Behind the address itself, there is a newer one on its way.
    if (inAddress === mine.current || inAddress !== inBar()) return
    mine.current = inAddress
    const now = ++turn.current
    window.clearTimeout(timer.current)
    setProblem('')
    setChosen('')
    setWaiting(inAddress.startsWith(KEPT))
    if (!inAddress.startsWith(KEPT)) return setGroup(read(inAddress, name))
    void api.get<{ filters: string }>(`/sites/${site}/kept-filters/${inAddress.slice(KEPT.length)}`)
      .then((said) => ({ found: whole(said.filters) ? read(said.filters) : NONE, wrong: whole(said.filters) ? '' : 'These filters can’t be shown here.' }),
        (e: unknown) => ({ found: NONE, wrong: e instanceof ApiError ? e.message : 'These filters didn’t load.' }))
      .then(({ found, wrong }) => {
        if (turn.current !== now) return
        setGroup(found)
        setProblem(wrong && `${wrong} None of them are used.`)
        setWaiting(false)
      })
  }, [site, inAddress, name, tries])
  // Only for those the address still names.
  const retry = problem && inAddress.startsWith(KEPT) ? () => {
    mine.current = ''
    setTries((n) => n + 1)
  } : undefined
  const put = (text: string) => {
    mine.current = text
    if (text !== inBar()) changing.current({ filters: text })
  }
  const set = (next: Group) => {
    const now = ++turn.current
    window.clearTimeout(timer.current)
    if (next.items.length === 0) setChosen('')
    setGroup(next)
    setProblem('')
    const text = write(next)
    const long = tooLong(text)
    setWaiting(long)
    if (!long) return put(text)
    // For a moment this screen is still up under the next one's address.
    const from = window.location.pathname
    // Someone may still be typing, and each one kept stays.
    timer.current = window.setTimeout(() => {
      const asked = () => here.current && turn.current === now && window.location.pathname === from
      if (!asked()) return
      if (new Blob([JSON.stringify({ filters: text })]).size > SENT_MOST) {
        put('')
        setProblem('This list is over 2.5 MB, which is too long. None of these filters are used.')
        return setWaiting(false)
      }
      api.post<{ id: string }>(`/sites/${site}/kept-filters`, { filters: text })
        .then((kept) => { if (asked()) put(KEPT + kept.id) })
        .catch((e: unknown) => {
          if (!asked()) return
          put('')
          setProblem(`${e instanceof ApiError ? e.message : 'Something went wrong.'} None of these filters are used.`)
        })
        .finally(() => { if (turn.current === now) setWaiting(false) })
    }, 600)
  }
  const reset = () => {
    turn.current++
    window.clearTimeout(timer.current)
    mine.current = ''
    setProblem('')
    setChosen('')
    setWaiting(false)
    setGroup(NONE)
  }
  const { data } = useLoad(() => api.get<SiteGroups>(`/sites/${site}/groups`), [site])
  const given = useMemo(() => givenBy(data), [data])
  return { site, given, group, set, reset, problem, waiting, retry, chosen, setChosen, asked: problem ? '' : inAddress.startsWith(KEPT) ? inAddress : write(read(inAddress, name)) }
}
/** The site's groups and tags to choose from. Nothing until they are known. */
export function givenBy(data: SiteGroups | null | undefined): Given {
  if (!data) return {}
  const of = (kind: 'page' | 'query'): Choice[] => {
    const rows = data.groups.filter((g) => g.kind === kind)
    return [...(rows.some((g) => g.priority) ? [[PRIORITY, 'Any priority'] as Choice] : []), ...rows.map((g): Choice => [g.id, g.name])]
  }
  return { page_group: of('page'), query_group: of('query'), tag: data.tags.map((t) => [t.id, t.name]) }
}
export type Used = ReturnType<typeof useFilters>

type Offer = { figures: boolean; compared: boolean; offer?: Field[]; countries?: Choice[] }
/** The first is what a new one starts on. */
const PAGES: Field[] = ['address', ...FIELDS.map(([f]) => f).filter((f) => f !== 'address' && f !== 'country' && f !== 'device')]
const box = 'h-9 min-w-0 rounded-lg border bg-background px-2.5 text-foreground outline-none focus:ring-2 focus:ring-ring max-sm:h-10'
const HINTS: Partial<Record<Operator, string>> = { matches: 'Same regex as Search Console, such as ^how|^what', not_matches: 'Same regex as Search Console, such as ^how|^what' }

export function Filters({ filters, figures, compared, offer = PAGES, countries = [] }: Offer & { filters: Used }) {
  const { group, set, problem, waiting } = filters
  const given: Given = { ...filters.given, country: countries }
  // Without any groups there is nothing to choose from.
  const has = (on: Field) => on === 'country' || !choices(on, given) || choices(on, given)!.length > 0
  const could = (on: Field, needs: boolean) => offer.includes(on) && (figures || !needs) && (compared || !on.endsWith('_change'))
  const can = (on: Field, needs: boolean) => has(on) && could(on, needs)
  const fields = FIELDS.filter(([on, , needs]) => can(on, needs))
  const count = problem ? 0 : every(used(group, compared)).length
  const quick = QUICK.filter((q) => can(q.filter.on, q.needs) && (q.filter.value !== PRIORITY || choices(q.filter.on, given)!.some(([v]) => v === PRIORITY)))
  return (
    <Popover>
      <PopoverTrigger disabled={waiting && group.items.length === 0} render={<button className="btn max-sm:h-10" />}>
        <ListFilter className="size-3.5" />Filters{count > 0 && <span className="tabular-nums text-muted-foreground">{count}</span>}
      </PopoverTrigger>
      <PopoverContent align="start" className="max-h-(--available-height) w-[min(560px,calc(100vw-1.5rem))] gap-3 overflow-y-auto p-3 text-[13.5px]">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Quick filters">
          {quick.map(({ label, filter, title }) => {
            const on = group.items.some((x) => same(x, filter))
            const rest = group.items.filter((x) => isGroup(x) || ready(x))
            return <button key={label} title={title} aria-pressed={on} className={`btn ${on ? 'bg-accent!' : ''}`} onClick={() => set({ ...group, items: on ? group.items.filter((x) => !same(x, filter)) : [...rest, filter] })}>{label}</button>
          })}
        </div>
        <Saved filters={filters} can={(on) => FIELDS.some(([f, , needs]) => f === on && could(on, needs))} />
        <Conditions group={group} set={set} fields={fields} given={given} first={offer.find((on) => fields.some(([f]) => f === on)) ?? 'address'} />
        {problem && <p className="text-over">{problem}</p>}
      </PopoverContent>
    </Popover>
  )
}

/** Those saved for this site that this screen can use, and saving the ones in use. */
function Saved({ filters: { site, group, set, chosen, setChosen }, can }: { filters: Used; can: (on: Field) => boolean }) {
  const allowed = useCan()
  const { data, reload } = useLoad(() => api.get<SavedFilter[]>(`/sites/${site}/saved-filters`), [site])
  const [name, setName] = useState<string | null>(null)
  const [shared, setShared] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const text = write(group)
  const listed = (data ?? []).filter((s) => whole(s.filters) && every(read(s.filters)).every((f) => can(f.on)))
  const alikes = listed.filter((s) => alike(s.filters, text))
  // Two people can save the same ones, so the one that was pressed comes first, then one's own.
  const same = alikes.find((s) => s.id === chosen) ?? alikes.find((s) => s.mine) ?? alikes[0]
  const from = same ?? (text ? listed.find((s) => s.id === chosen) : undefined)
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setProblem('')
    try {
      await work()
      setName(null)
      await reload()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  const at = (s: SavedFilter) => `/sites/${site}/saved-filters/${s.id}`
  return (
    <>
      {listed.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Saved filters">
          <span className="text-muted-foreground">Saved</span>
          {listed.map((s) => (
            <button key={s.id} title={s.shared ? 'Shared with the workspace' : 'Only you can see this'} aria-pressed={s === same} className={`btn max-w-full ${s === same ? 'bg-accent!' : ''}`} onClick={() => { setChosen(s.id); set(s === same ? NONE : read(s.filters)) }}>
              <span className="truncate">{s.name}</span>{s.shared && <Users aria-label="Shared" className="size-3.5 flex-none text-muted-foreground" />}
            </button>
          ))}
        </div>
      )}
      {group.items.length > 0 && name === null && (
        <div className="flex flex-wrap items-center gap-1.5">
          {text && !same && <button className="btn" onClick={() => { setShared(false); setName('') }}>Save these filters</button>}
          {from?.can_change && !same && <button className="btn max-w-full" disabled={busy} onClick={() => void run(() => api.patch(at(from), { filters: text }))}><span className="truncate">Update {from.name}</span></button>}
          {same?.can_change && allowed('change') && <button className="btn" disabled={busy} onClick={() => void run(() => api.patch(at(same), { shared: !same.shared }))}>{same.shared ? 'Stop sharing' : 'Share with the workspace'}</button>}
          {same?.can_change && <button className="btn max-w-full" disabled={busy} onClick={() => void run(() => api.delete(at(same)))}><span className="truncate">Delete {same.name}</span></button>}
          <button className="btn ml-auto" onClick={() => set(NONE)}>Clear all</button>
        </div>
      )}
      {name !== null && (
        <form className="flex flex-wrap items-center gap-2 rounded-lg border p-2" onSubmit={(e) => { e.preventDefault(); if (name.trim() && text) void run(async () => setChosen((await api.post<SavedFilter>(`/sites/${site}/saved-filters`, { name, filters: text, shared })).id)) }}>
          <input aria-label="Name" placeholder="Name" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className={`${box} flex-[1_1_100%]`} />
          {allowed('change') && <label className="flex items-center gap-2"><input type="checkbox" className="size-4 accent-(--brand)" checked={shared} onChange={(e) => setShared(e.target.checked)} />Share with the workspace</label>}
          <span className="flex gap-2">
            <button type="submit" className="btn" disabled={busy || !name.trim() || !text}>Save</button>
            <button type="button" className="btn" onClick={() => setName(null)}>Cancel</button>
          </span>
        </form>
      )}
      {problem && <p role="alert" className="text-over">{problem}</p>}
    </>
  )
}

/** The rows of one group. A group can hold others, one level down. */
export function Conditions({ group, set, fields, given, first, inside = false, rules = false }: { group: Group; set: (group: Group) => void; fields: typeof FIELDS; given: Given; first: Field; inside?: boolean; /** They make up a group and don't filter a list. */ rules?: boolean }) {
  const put = (n: number, next: Item) => set({ ...group, items: group.items.map((item, i) => (i === n ? next : item)) })
  const drop = (n: number) => set({ ...group, items: group.items.filter((_, i) => i !== n) })
  const other = group.join === 'all' ? 'any' : 'all'
  return (
    <>
      {group.items.length > 1 && (
        <label className="flex items-center gap-2 text-muted-foreground">
          Match
          <select aria-label={!inside ? 'Match' : rules ? 'Match in this set' : 'Match in this group'} className={`${box} h-8`} value={group.join} onChange={(e) => set({ ...group, join: e.target.value as Group['join'] })}>
            <option value="all">all of these</option>
            <option value="any">any of these</option>
          </select>
        </label>
      )}
      {group.items.map((item, n) => (isGroup(item) ? (
        <div key={n} role="group" aria-label={`${rules ? 'Set' : 'Group'} ${n + 1}`} className="flex flex-col gap-2 rounded-lg border p-2">
          <Conditions inside rules={rules} group={item} set={(next) => (next.items.length ? put(n, next) : drop(n))} fields={fields} given={given} first={first} />
        </div>
      ) : <Row key={n} label={`${rules ? 'Rule' : inside ? 'Condition' : 'Filter'} ${n + 1}`} filter={item} put={(next) => put(n, next)} drop={() => drop(n)} fields={fields} given={given} rules={rules} />))}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" onClick={() => set({ ...group, items: [...group.items, make(first)] })}><Plus className="size-3.5" />{rules ? 'Add rule' : inside ? 'Add to group' : 'Add filter'}</button>
        {!inside && group.items.length > 0 && <button type="button" className="btn" onClick={() => set({ ...group, items: [...group.items, { join: other, items: [make(first), make(first)] }] })}><Plus className="size-3.5" />{rules ? 'Add rule group' : 'Add group'}</button>}
      </div>
    </>
  )
}

function Row({ label, filter: f, put, drop, fields, given, rules }: { rules: boolean; label: string; filter: Filter; put: (next: Filter) => void; drop: () => void; fields: typeof FIELDS; given: Given }) {
  const set = choices(f.on, given)
  const shown = fields.some(([on]) => on === f.on) ? fields : FIELDS.filter((field) => field[0] === f.on || fields.includes(field))
  const start = (on: Field) => put(given[on] ? make(on, 'is', given[on][0]?.[0] ?? '') : make(on))
  const operate = (operator: Operator) => put({ ...f, operator, to: operator === 'between' ? f.to : '' })
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label={label}>
      <select aria-label="Filter by" className={`${box} w-[150px] pointer-coarse:w-[180px] max-sm:flex-[1_1_40%]`} value={f.on} onChange={(e) => start(e.target.value as Field)}>
        {shown.map(([on, name]) => <option key={on} value={on}>{name}</option>)}
      </select>
      <select aria-label="Condition" className={`${box} pointer-coarse:w-[170px] max-sm:flex-[1_1_40%] ${set ? 'w-[76px]' : 'w-[146px]'}`} value={f.operator} onChange={(e) => operate(e.target.value as Operator)}>
        {operators(f.on).map(([o, name]) => <option key={o} value={o}>{name}</option>)}
      </select>
      {set ? (
        <select aria-label="Value" className={`${box} flex-1 max-sm:basis-[60%]`} value={f.value} onChange={(e) => put({ ...f, value: e.target.value })}>
          {!set.some(([v]) => v === f.value) && <option value={f.value}>{f.on === 'country' ? f.value : given[f.on] ? 'Deleted' : '…'}</option>}
          {set.map(([v, name]) => <option key={v} value={v}>{name}</option>)}
        </select>
      ) : isList(f) ? (
        <span className="order-last flex basis-full flex-col gap-1">
          <textarea aria-label="List, one on each line" placeholder="One on each line" rows={4} spellCheck={false} value={f.value} onChange={(e) => put({ ...f, value: e.target.value })} className={`${box} h-auto! resize-y py-1.5`} />
          <span className="text-[12.5px] tabular-nums text-muted-foreground">{lines(f.value).length} in the list</span>
        </span>
      ) : (
        <span className="flex min-w-[150px] flex-1 items-center gap-2 max-sm:basis-[60%]">
          <input aria-label="Value" autoFocus={!f.value} spellCheck={false} placeholder={HINTS[f.operator]} inputMode={isNumber(f.on) ? 'decimal' : undefined} value={f.value} onChange={(e) => put({ ...f, value: e.target.value })} className={`${box} w-14 flex-1`} />
          {f.operator === 'between' && <><span className="text-muted-foreground">to</span><input aria-label="Highest value" inputMode="decimal" value={f.to} onChange={(e) => put({ ...f, to: e.target.value })} className={`${box} w-14 flex-1`} /></>}
        </span>
      )}
      <button type="button" aria-label={rules ? 'Remove rule' : 'Remove filter'} className="tool tool-touch ml-auto flex-none" onClick={drop}><X className="size-4" /></button>
    </div>
  )
}

export function Chips({ filters: { group, set, reset, problem, retry, waiting, given }, compared = true, countries = [] }: { filters: Used; /** Without fair dates to compare, one by a change does nothing and isn't shown. */ compared?: boolean; countries?: Choice[] }) {
  const shown = group.items.flatMap((item) => {
    const [use] = used({ join: 'all', items: [item] }, compared).items
    return use ? [[item, describe(use, { ...given, country: countries })] as const] : []
  })
  if (problem) return (
    <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
      <p role="alert" className="text-over">{problem}</p>
      {retry && <><button className="btn max-sm:h-10" onClick={retry}>Try again</button><button className="btn max-sm:h-10" onClick={() => { reset(); set(NONE) }}>Clear filters</button></>}
    </div>
  )
  if (shown.length === 0) return null
  return (
    <ul className={`flex flex-wrap items-center gap-1.5 ${waiting ? 'opacity-60' : ''}`} aria-busy={waiting} aria-label="Filters in use">
      {shown.map(([item, said], n) => (
        <Fragment key={n}>
          {n > 0 && group.join === 'any' && <li className="text-[12.5px] text-muted-foreground">or</li>}
          <li className="flex max-w-full items-center gap-1 rounded-lg bg-accent py-1 pl-2.5 pr-1 text-[12.5px]">
            <span className="min-w-0 wrap-anywhere">{said}</span>
            <button aria-label={`Remove filter: ${said}`} className="grid size-6 flex-none place-items-center rounded-md hover:bg-foreground/10 max-sm:size-8" onClick={() => set({ ...group, items: group.items.filter((x) => x !== item) })}><X className="size-3.5" /></button>
          </li>
        </Fragment>
      ))}
    </ul>
  )
}

/** For a screen with nothing to show because the server turned its filters away. */
export function ClearFilters({ filters: { asked, reset }, change }: { filters: Used; change: (next: Record<string, string>) => void }) {
  return asked ? <button className="btn" onClick={() => { reset(); change({ filters: '' }) }}>Clear filters</button> : null
}
