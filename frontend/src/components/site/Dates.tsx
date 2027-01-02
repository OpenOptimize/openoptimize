// The dates a site's figures are for, and the dates beside them: named ones, or any two days picked
// from a calendar that shows which days have figures.
import { useEffect, useRef, useState } from 'react'
import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { beside, daysFrom, lengthOf, monthOf, plusDays, RANGES, rangesOf, spelled, weeksOf } from '@/lib/days'
import { useNarrow } from '@/lib/page'
import { daysName } from '@/lib/sites'
import type { DateSearch, DayRange } from '@/lib/types'
import { Pick, primary } from './bits'

type Next = { range?: string; compare?: string }
/** Two days, of which the second may still be to come. */
type Picked = { start: string; end: string }

const monthName = (month: string) => new Date(`${month}T00:00:00Z`).toLocaleDateString('en-AU', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const dayName = (day: string) => new Date(`${day}T00:00:00Z`).toLocaleDateString('en-AU', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
/** Both are there and the right way round. A year half typed isn't there yet. */
const whole = (p: Picked): p is DayRange => [p.start, p.end].every((d) => d.length === 10 && d > '2000') && p.start <= p.end

/** `asked` is the address, which is ahead of the figures while they load. `alone` is for a screen that compares with nothing. */
export function Dates({ search, asked, change, alone = false }: { search: DateSearch; asked: URLSearchParams; change: (next: Next) => void; alone?: boolean }) {
  const [open, setOpen] = useState(false)
  if (!search.period || !search.first || !search.last) return null
  const named = RANGES[search.range]
  const range = daysName(search.period.start, search.period.end)
  const against = !search.before ? '' : search.compare === 'last_year' ? 'vs last year' : search.compare === 'previous' ? 'vs previous period' : `vs ${daysName(search.before.start, search.before.end)}`
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" className="btn min-w-0 max-sm:h-10 max-sm:w-full" title={[named && range, search.before && `vs ${daysName(search.before.start, search.before.end)}`].filter(Boolean).join(' ')} />}>
        <CalendarDays aria-hidden className="size-4 flex-none text-muted-foreground" />
        <span className="sr-only">Dates: </span>
        <span className="truncate">{named ?? range}{against && <span className="font-normal text-muted-foreground"> {against}</span>}</span>
        <ChevronDown aria-hidden className="ml-auto size-3.5 flex-none text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent align="end" aria-label="Dates" className="w-auto gap-0 p-0 text-[13.5px]">
        <Chooser search={search} asked={asked} first={search.first} last={search.last} period={search.period} alone={alone} close={() => setOpen(false)} change={change} />
      </PopoverContent>
    </Popover>
  )
}

function Chooser({ search, asked, first, last, period, alone, change, close }: { search: DateSearch; asked: URLSearchParams; first: string; last: string; period: DayRange; alone: boolean; change: (next: Next) => void; close: () => void }) {
  const phone = useNarrow(760)
  const within = (p: Picked) => whole(p) && p.start >= first && p.end <= last
  // From the address where it can be answered, and from what came of it where it can't.
  const [start] = useState(() => {
    const range = asked.get('range') || '28', against = alone ? 'none' : asked.get('compare') || 'previous'
    const own = daysFrom(range), other = daysFrom(against)
    const now = own && within(own) ? { name: '', days: own } : search.spans[range] ? { name: range, days: search.spans[range] } : { name: RANGES[search.range] ? search.range : '', days: period }
    const custom = other && within(other) ? other : daysFrom(search.compare)
    return { ...now, compare: !other ? against : custom ? 'custom' : search.compare || 'previous', other: custom ?? search.before }
  })
  const [name, setName] = useState(start.name)
  const [days, setDays] = useState<Picked>(start.days)
  const [compare, setCompare] = useState(start.compare)
  const [other, setOther] = useState<Picked>(start.other ?? { start: '', end: '' })
  // Which two days the calendar is picking.
  const [picking, setPicking] = useState<'days' | 'other'>('days')
  const newest = (day: string) => monthOf(day, phone ? 0 : -1)
  const [month, setMonth] = useState(newest(start.days.end))

  const could = (c: string) => whole(days) && beside(days, c, first) !== null
  // What the server falls back to when every day of the one chosen isn't held.
  const against = compare === 'custom' || compare === 'none' || could(compare) ? compare : ['previous', 'last_year'].find(could) ?? 'none'
  const shown = against === 'custom' ? other : whole(days) ? beside(days, against, first) : null
  const names = rangesOf(search)
  const choose = (n: string) => {
    const span = search.spans[n]
    if (!span) return
    setName(n)
    setDays(span)
    setPicking('days')
    setMonth(newest(span.end))
  }
  const put = (next: Picked) => {
    if (picking === 'other') setOther(next)
    else {
      setDays(next)
      setName('')
    }
  }
  const pick = (day: string) => {
    const now = picking === 'other' ? other : days
    // The first day of a new pair, or the second, whichever way round they were picked.
    if (!now.start || now.end) put({ start: day, end: '' })
    else put(day < now.start ? { start: day, end: now.start } : { start: now.start, end: day })
  }
  // One with a name is always offered whole, even when the first of its days came before any figures.
  const ready = (name !== '' || within(days)) && (against !== 'custom' || within(other))
  const apply = () => {
    if (!ready) return
    const range = name || spelled(days)
    const beside = compare === 'custom' ? spelled(other) : compare
    // Both, so what is asked for is what was shown here. The usual ones are left out of the address.
    change({ range: range === '28' ? '' : range, ...(!alone && { compare: beside === 'previous' ? '' : beside }) })
    close()
  }
  const fields = (label: string, value: Picked, which: 'days' | 'other') => (
    <Fields label={label} value={value} first={first} last={last} on={against === 'custom' && picking === which} focus={() => setPicking(which)} set={(next) => {
      if (which === 'other') setOther(next)
      else {
        setDays(next)
        setName('')
      }
      if (within(next)) setMonth(newest(next.end))
    }} />
  )
  return (
    <form noValidate className="flex" onSubmit={(e) => { e.preventDefault(); apply() }}>
      {!phone && (
        <div role="group" aria-label="Ranges" className="w-[148px] flex-none border-r p-2">
          {names.map((n) => <button key={n} type="button" aria-pressed={name === n} className={`nav-item ${name === n ? 'bg-accent! text-foreground!' : ''}`} onClick={() => choose(n)}>{RANGES[n]}</button>)}
        </div>
      )}
      <div className="min-w-0 space-y-3 p-3">
        {phone && <Pick label="Range" value={name} set={choose} options={[...(name ? [] : [['', 'Custom'] as [string, string]]), ...names.map((n): [string, string] => [n, RANGES[n]!])]} />}
        {fields('Dates', days, 'days')}
        {!alone && <div className="flex flex-wrap items-center gap-2">
          <Pick label="Compare with" className="max-sm:w-full" value={against} set={(c) => {
            setCompare(c)
            setPicking(c === 'custom' ? 'other' : 'days')
            // Starts from the dates it was comparing with, to change from there.
            if (c === 'custom' && shown) setOther(shown)
            if (c === 'custom' && shown?.end) setMonth(newest(shown.end))
          }} options={[
            ...(could('previous') ? [['previous', 'Previous period'] as [string, string]] : []),
            ...(could('last_year') ? [['last_year', 'Last year'] as [string, string]] : []),
            ['custom', 'Custom dates'], ['none', 'No comparison'],
          ]} />
          {against !== 'custom' && shown && whole(shown) && <span className="text-muted-foreground">{daysName(shown.start, shown.end)}</span>}
          {against === 'custom' && fields('Compared dates', other, 'other')}
        </div>}
        <Calendar months={phone ? 1 : 2} month={month} setMonth={setMonth} first={first} last={last} empty={search.empty} days={days} other={shown} picking={picking} pick={pick} />
        {/* Stays in reach where the window is too short for the whole picker. */}
        <div className="sticky bottom-0 -mx-3 -mb-3 flex items-center gap-2 bg-popover p-3">
          {search.empty.length > 0 && <span className="mr-auto text-[12.5px] text-muted-foreground"><s>12</s> No figures</span>}
          <button type="button" className="btn ml-auto max-sm:h-10" onClick={close}>Cancel</button>
          <button className={primary} disabled={!ready}>Apply</button>
        </div>
      </div>
    </form>
  )
}

function Fields({ label, value, set, first, last, on, focus }: { label: string; value: Picked; set: (value: Picked) => void; first: string; last: string; on: boolean; focus: () => void }) {
  const box = `h-8 min-w-0 flex-1 rounded-lg border bg-transparent px-2 tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-calendar-picker-indicator]:hidden max-sm:h-10 ${on ? 'border-foreground' : ''}`
  return (
    <div role="group" aria-label={label} className="flex items-center gap-2 max-sm:w-full">
      <input type="date" aria-label="From" className={box} min={first} max={last} value={value.start} onFocus={focus} onChange={(e) => set({ ...value, start: e.target.value })} />
      <span className="text-muted-foreground">to</span>
      <input type="date" aria-label="To" className={box} min={first} max={last} value={value.end} onFocus={focus} onChange={(e) => set({ ...value, end: e.target.value })} />
      <span className="w-14 flex-none text-right text-[12.5px] tabular-nums text-muted-foreground">{whole(value) && (lengthOf(value) === 1 ? '1 day' : `${lengthOf(value)} days`)}</span>
    </div>
  )
}

function Calendar({ months, month, setMonth, first, last, empty, days, other, picking, pick }: { months: number; month: string; setMonth: (month: string) => void; first: string; last: string; empty: string[]; days: Picked; other: Picked | null; picking: 'days' | 'other'; pick: (day: string) => void }) {
  const without = new Set(empty)
  const list = Array.from({ length: months }, (_, n) => monthOf(month, n))
  const end = plusDays(monthOf(month, months), -1)
  const seen = (day: string) => day >= month && day <= end && day >= first && day <= last
  const active = picking === 'other' ? other : days
  // One day at a time can be reached with Tab. The arrow keys move between them.
  const [{ at, turn }, setAt] = useState({ at: '', turn: 0 })
  const stop = [at, active?.start, active?.end, last, end, month > first ? month : first].find((d) => d && seen(d)) ?? ''
  const box = useRef<HTMLDivElement>(null)
  const moved = useRef(false)
  useEffect(() => {
    if (!moved.current) return
    moved.current = false
    box.current?.querySelector<HTMLElement>(`[data-day="${at}"]`)?.focus()
  }, [at, turn])
  const onKey = (e: React.KeyboardEvent, day: string) => {
    const steps: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }
    let to = ''
    if (steps[e.key]) to = plusDays(day, steps[e.key]!)
    else if (e.key === 'PageUp' || e.key === 'PageDown') {
      const there = monthOf(day, e.key === 'PageUp' ? -1 : 1)
      const lastOf = plusDays(monthOf(there, 1), -1)
      to = plusDays(there, Number(day.slice(8)) - 1)
      if (to > lastOf) to = lastOf
    }
    if (!to) return
    e.preventDefault()
    to = to < first ? first : to > last ? last : to
    moved.current = true
    if (to < month) setMonth(monthOf(to))
    if (to > end) setMonth(monthOf(to, 1 - months))
    setAt({ at: to, turn: turn + 1 })
  }
  const inside = (p: Picked | null, day: string) => !!p && (p.end ? day >= p.start && day <= p.end : day === p.start)
  return (
    <div ref={box} className="relative flex gap-6">
      <button type="button" aria-label="Earlier" className="tool absolute left-0 top-0 grid place-items-center disabled:opacity-30" disabled={month <= first} onClick={() => setMonth(monthOf(month, -1))}><ChevronLeft className="size-4" /></button>
      <button type="button" aria-label="Later" className="tool absolute right-0 top-0 grid place-items-center disabled:opacity-30" disabled={end >= last} onClick={() => setMonth(monthOf(month, 1))}><ChevronRight className="size-4" /></button>
      {list.map((m) => (
        <table key={m} className="w-[238px] table-fixed border-collapse text-center tabular-nums max-sm:w-full">
          <caption className="h-[30px] font-medium leading-[30px]" aria-live="polite">{monthName(m)}</caption>
          <thead><tr>{WEEKDAYS.map((w) => <th key={w} scope="col" abbr={w} className="h-7 text-[12px] font-normal text-muted-foreground">{w.slice(0, 2)}</th>)}</tr></thead>
          <tbody>
            {weeksOf(m).map((week, n) => (
              <tr key={n}>
                {week.map((day, i) => {
                  if (!day) return <td key={i} />
                  const chosen = inside(days, day)
                  const edge = chosen && (day === days.start || day === days.end)
                  const compared = inside(other, day)
                  const none = without.has(day)
                  return (
                    <td key={i} className={`p-0 py-px ${chosen ? 'bg-accent bg-clip-content' : ''} ${day === days.start ? 'rounded-l-lg' : ''} ${day === days.end || (day === days.start && !days.end) ? 'rounded-r-lg' : ''}`}>
                      <button
                        type="button"
                        data-day={day}
                        tabIndex={day === stop ? 0 : -1}
                        disabled={day < first || day > last}
                        aria-pressed={chosen || compared}
                        aria-label={`${dayName(day)}${none ? ', no figures' : ''}${compared && !chosen ? ', compared' : ''}`}
                        className={`relative h-8 w-full rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:text-muted-foreground disabled:opacity-40 max-sm:h-10 ${edge ? 'bg-primary font-semibold text-primary-foreground' : `enabled:hover:bg-accent ${none ? 'text-muted-foreground line-through' : ''}`}`}
                        onClick={() => { setAt({ at: day, turn }); pick(day) }}
                        onKeyDown={(e) => onKey(e, day)}
                      >
                        {Number(day.slice(8))}
                        {compared && <span aria-hidden className="absolute inset-x-1 bottom-0.5 h-0.5 rounded-full bg-muted-foreground" />}
                      </button>
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  )
}
