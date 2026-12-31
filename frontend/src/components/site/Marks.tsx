// What changed and when, on any chart of a site's figures (decision 0170). Put a chart inside
// <Marked> and it shows them. A chart outside one is drawn as if there were none.
import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Plus } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api } from '@/lib/api'
import { glyphs, googleToday, MARK_KINDS, QUIET, marksAt, placeMarks, type Placed } from '@/lib/marks'
import { useCan } from '@/lib/session'
import { count, daysName, shortAddress } from '@/lib/sites'
import type { DayRange, Mark, MarkKind, MarkList, NamedPage, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { NoteDialog } from './NoteDialog'

const KEPT = 'openoptimize.marks-hidden'

// Shared by every chart on the page: a page's panel is open over the site's own chart.
let off: MarkKind[] | null = null
const watching = new Set<() => void>()
const watch = (tell: () => void) => { watching.add(tell); return () => void watching.delete(tell) }
/** The kinds someone turned off, in this browser. */
function kindsOff() {
  if (off) return off
  try {
    const kept = (localStorage.getItem(KEPT) ?? QUIET.join()).split(',')
    off = MARK_KINDS.map(({ kind }) => kind).filter((kind) => kept.includes(kind))
  } catch {
    off = [...QUIET]
  }
  return off
}
function flip(kind: MarkKind) {
  const was = kindsOff()
  off = was.includes(kind) ? was.filter((k) => k !== kind) : [...was, kind]
  try {
    localStorage.setItem(KEPT, off.join(','))
  } catch {
    // Not kept for next time. It still holds until the page is left.
  }
  watching.forEach((tell) => tell())
}

/** Everything on the page that shows a site's marks, to load them again when one is written. */
const loaders = new Map<() => void, string>()

type Shared = {
  site: Site
  marks: Mark[]
  all: Mark[]
  failed: boolean
  retry: () => void
  hidden: MarkKind[]
  /** Opens the note form for these days. Left out for those who can't write one. */
  add?: (days: DayRange) => void
}
const Shown = createContext<Shared | null>(null)

/** Loads the marks once for every chart inside. They come second: a chart never waits for them or fails with them. */
export function Marked({ site, days, page, children }: { site: Site; days: DayRange | null; page?: NamedPage & { id: string }; children: ReactNode }) {
  const can = useCan()
  const hidden = useSyncExternalStore(watch, kindsOff)
  const [adding, setAdding] = useState<DayRange | null>(null)
  const { data, error, reload } = useLoad(
    () => (days ? api.get<MarkList>(`/sites/${site.id}/marks?${new URLSearchParams({ start: days.start, end: days.end, ...(page && { page: page.id }) })}`) : Promise.resolve(null)),
    [site.id, days?.start, days?.end, page?.id],
  )
  useEffect(() => {
    const again = () => void reload()
    loaders.set(again, site.id)
    return () => void loaders.delete(again)
  }, [site.id, reload])
  const all = data?.marks ?? []
  return (
    <Shown value={{ site, all, marks: all.filter((m) => !hidden.includes(m.kind)), failed: !!error, retry: () => void reload(), hidden, add: can('change') ? setAdding : undefined }}>
      {children}
      {adding && <NoteDialog site={site} days={adding} pages={page && [page]} saved={() => loaders.forEach((of, again) => { if (of === site.id) again() })} close={() => setAdding(null)} />}
    </Shown>
  )
}

/** What a chart needs to show the marks on its own points. */
export function useMarks(points: DayRange[], step: number) {
  const shown = useContext(Shown)
  const placed = shown ? placeMarks(shown.marks, points) : []
  const add = shown?.add
  const at = (n: number) => marksAt(placed, n, step)
  return {
    placed,
    at,
    /** For a screen reader, after the figures. */
    say: (n: number) => at(n).map((m) => `. ${named(m)}${days(m)}: ${m.title}${about(m)}`).join(''),
    hint: add ? ' Press Enter to add a note.' : '',
    /** For the chart itself: a press on a day, or Enter on the one being read, starts a note there. */
    press: add && ((n: number | null) => {
      const point = n === null ? undefined : points[n]
      if (point) add({ start: point.start, end: point.end })
    }),
  }
}

const days = (m: Mark) => ` ${m.end === null ? `since ${daysName(m.start, m.start)}` : daysName(m.start, m.end)}`
const named = (m: Mark) => ({ note: 'Note', send: 'Sent', update: 'Google', page: 'Pages', test: 'SEO test', move: 'Moved' })[m.kind]

/** Which pages it is about. Nothing for one about the whole site. */
const about = (m: Mark) => (m.pages.length > 1 ? `, on ${count(m.pages.length)} pages` : m.pages[0] ? `, on ${m.pages[0].title || m.pages[0].address}` : '')

/** A shape for each kind, so none depends on telling colors apart. */
export function Shape({ kind, x = 5, y = 5 }: { kind: MarkKind; x?: number; y?: number }) {
  const paint = { fill: 'var(--foreground)', stroke: 'var(--panel)', strokeWidth: 1.5 }
  if (kind === 'send') return <path d={`M${x} ${y - 5}L${x + 5} ${y + 4}H${x - 5}Z`} {...paint} />
  if (kind === 'update') return <path d={`M${x} ${y - 5}L${x + 5} ${y}L${x} ${y + 5}L${x - 5} ${y}Z`} {...paint} />
  if (kind === 'page') return <rect x={x - 4} y={y - 4} width="8" height="8" {...paint} />
  if (kind === 'test') return <path d={`M${x - 5} ${y - 4}H${x + 5}L${x} ${y + 5}Z`} {...paint} />
  if (kind === 'move') return <path d={`M${x - 5} ${y - 5}L${x + 5} ${y}L${x - 5} ${y + 5}Z`} {...paint} />
  return <circle cx={x} cy={y} r="4" {...paint} />
}
const Icon = ({ kind }: { kind: MarkKind }) => <svg aria-hidden width="10" height="10" className="flex-none overflow-visible"><Shape kind={kind} /></svg>

/** Drawn over the lines, along the foot of the plot. */
export function MarkLayer({ placed, x, step, foot }: { placed: Placed[]; x: (n: number) => number; step: number; foot: number }) {
  const drawn = glyphs(placed, step)
  const y = (row: number) => foot - 1 - row * 11
  return (
    <g aria-hidden pointerEvents="none">
      {placed.filter((p) => p.mark.kind === 'update').map(({ mark, from, to }) => <rect key={mark.id} data-band x={x(from) - 1} width={x(to) - x(from) + 2} y={0} height={foot} fill="var(--foreground)" opacity="0.05" />)}
      {placed.filter((p) => p.to > p.from).map(({ mark, from, to }) => {
        const row = drawn.find((g) => g.kind === mark.kind)?.row ?? 0
        return <line key={`${mark.kind}${mark.id}`} data-span={mark.kind} x1={x(from)} x2={x(to)} y1={y(row)} y2={y(row)} stroke="var(--foreground)" strokeWidth="2" opacity="0.45" />
      })}
      {drawn.map((g) => <g key={`${g.kind}${g.n}`} data-mark={g.kind}><Shape kind={g.kind} x={x(g.n)} y={y(g.row)} /></g>)}
    </g>
  )
}

const LINES = 4
/** Inside a chart's own tooltip, under the figures. A mark on just the day being read doesn't say it again. */
export function MarkLines({ marks, point }: { marks: Mark[]; point: DayRange }) {
  if (!marks.length) return null
  return (
    <ul className="mt-1.5 max-w-[260px] space-y-1 border-t pt-1.5">
      {marks.slice(0, LINES).map((m) => (
        <li key={`${m.kind}${m.id}`} className="flex gap-2">
          <span className="flex h-[1.5em] items-center"><Icon kind={m.kind} /></span>
          <span className="min-w-0"><span className="line-clamp-2 wrap-anywhere">{m.title}{about(m)}</span>{(m.start !== point.start || m.end !== point.end) && <span className="block text-muted-foreground">{days(m)}</span>}</span>
        </li>
      ))}
      {marks.length > LINES && <li className="text-muted-foreground">And {count(marks.length - LINES)} more</li>}
    </ul>
  )
}

/** Which kinds show, and a way to add a note. One for all the charts inside a <Marked>. */
export function MarksBar({ className = '' }: { className?: string }) {
  const shown = useContext(Shown)
  if (!shown) return null
  const { site, all, failed, retry, hidden, add } = shown
  const today = googleToday()
  return (
    <div className={`flex items-center gap-1 ${className}`}>
      <Popover>
        <PopoverTrigger render={<button type="button" className="tool flex! w-auto! items-center whitespace-nowrap px-2 text-[12.5px] font-medium max-sm:h-10" />}>Marks</PopoverTrigger>
        <PopoverContent align="end" className="w-64 gap-0 p-1 text-[13.5px]">
          {MARK_KINDS.map(({ kind, label }) => {
            const on = !hidden.includes(kind)
            return (
              <button key={kind} type="button" role="switch" aria-checked={on} className="nav-item flex-none text-foreground! max-sm:h-10" onClick={() => flip(kind)}>
                <Icon kind={kind} />{label}
                {!failed && <span className="tabular-nums text-muted-foreground">{count(all.filter((m) => m.kind === kind).length)}</span>}
                <span className="toggle ml-auto" />
              </button>
            )
          })}
          {failed && <p className="px-2.5 py-1.5 text-muted-foreground">These didn’t load. <button type="button" className="font-medium text-foreground underline underline-offset-2" onClick={retry}>Try again</button></p>}
          <Link to={`/sites/${site.id}/changes`} className="nav-item flex-none max-sm:h-10">All changes</Link>
        </PopoverContent>
      </Popover>
      {add && <button type="button" className="tool flex! w-auto! items-center whitespace-nowrap gap-1 px-2 text-[12.5px] font-medium max-sm:h-10" onClick={() => add({ start: today, end: today })}><Plus aria-hidden className="size-3.5" />Add note</button>}
    </div>
  )
}

/** A page by its title, or by its address without the site's own part. */
export const pageName = (page: NamedPage, site: Site) => page.title || shortAddress(page.address, site.home)

/** A page's name, leading to it in Pages. One nobody has read leads to the page itself. */
export function PageLink({ site, page }: { site: Site; page: NamedPage }) {
  const name = pageName(page, site)
  const look = 'max-w-full truncate hover:text-foreground hover:underline'
  if (page.id === null) return <a href={page.address} target="_blank" rel="noreferrer" title={page.address} className={look}>{name}</a>
  return <Link to={`/sites/${site.id}/pages?${new URLSearchParams({ q: new URL(page.address).pathname, open: page.id })}`} title={page.address} className={look}>{name}</Link>
}
