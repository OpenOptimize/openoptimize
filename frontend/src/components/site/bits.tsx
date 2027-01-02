// The parts every site screen shares: its heading, dates, how a figure moved, and paging.
import { createContext, useContext, type MouseEvent, type ReactNode } from 'react'
import { ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react'
import { Link } from 'react-router'
import { useTitle } from '@/lib/page'
import { count, moved, shown, valueOf, type Measure } from '@/lib/sites'
import type { Numbers, Site } from '@/lib/types'
import { SiteMark } from '../SiteIcon'

export const primary = 'flex h-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40 max-sm:h-10'

/** `back` is the screen this one was opened from. */
export function SiteHead({ site, title, count: shownCount, back, children }: { site: Site; title: string; count?: string; back?: { to: string; label: string }; children?: ReactNode }) {
  useTitle(`${title}, ${site.name}`)
  return (
    <div className="flex flex-none flex-wrap items-center gap-2 px-6 pb-4 pt-5 max-sm:px-4 max-sm:pt-4">
      {back && <Link to={back.to} aria-label={`Back to ${back.label}`} title={back.label} className="tool tool-touch -ml-2 flex-none"><ChevronLeft aria-hidden className="size-4" /></Link>}
      <h1 className={`mr-auto flex min-w-0 items-center gap-2.5 text-[20px] font-bold tracking-[-0.02em] ${back ? 'max-sm:flex-1' : 'max-sm:w-full'}`}>
        {/* The menu names the site, and on a phone it is out of sight. */}
        <span className="flex sm:hidden"><SiteMark site={site} size={22} /></span>
        <span className="min-w-0 wrap-anywhere">{title}</span>
        <span className="sr-only">, {site.name}</span>
        {shownCount && <span className="text-[13.5px] font-normal tracking-normal tabular-nums text-muted-foreground">{shownCount}</span>}
      </h1>
      {children}
    </div>
  )
}

/** A menu with its chevron inside the same padding as the buttons beside it, as in Briefs. */
export function Pick({ label, value, set, options, className = '' }: { label: string; value: string; set: (value: string) => void; options: [string, string][]; className?: string }) {
  return (
    <span className={`relative flex ${className}`}>
      <select aria-label={label} value={value} onChange={(e) => set(e.target.value)} className="select h-8 w-full min-w-0 rounded-lg border text-foreground max-sm:h-10">
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute right-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
    </span>
  )
}

/** Named, because a lone “Clicks” reads as a filter. */
export function SortBy(props: Omit<Parameters<typeof Pick>[0], 'label' | 'className'>) {
  return <span className="flex items-center gap-2 text-muted-foreground"><span aria-hidden>Sort</span><Pick label="Sort by" {...props} /></span>
}

/** Compared with more or fewer days, so more clicks don't mean a gain. */
export const Uneven = createContext(false)

/** An arrow up always means better, so a position going from 12 to 9 points up. */
export function Change({ now, before, of }: { now: Numbers; before: Numbers; of: Measure }) {
  const change = moved(now, before, of)
  const uneven = useContext(Uneven)
  return change && <Moved change={{ ...change, better: uneven && (of === 'clicks' || of === 'impressions') ? null : change.better }} />
}

/** `better` is null when a gain can't be told from a loss. */
export function Moved({ change }: { change: { by: string; better: boolean | null; was: string } }) {
  if (change.better === null) return <span className="whitespace-nowrap text-[12.5px] tabular-nums text-muted-foreground">was {change.was}</span>
  return (
    <span title={`Was ${change.was}`} className={`whitespace-nowrap text-[12.5px] font-medium tabular-nums ${change.better ? 'text-good' : 'text-over'}`}>
      <span aria-hidden>{change.better ? '↑' : '↓'}</span>
      <span className="sr-only">{change.better ? 'better by ' : 'worse by '}</span>
      {change.by}
    </span>
  )
}

export function Figure({ now, before, of }: { now: Numbers; before: Numbers | null; of: Measure }) {
  return (
    <>
      <span className="block">{shown(valueOf(now, of), of)}</span>
      {before && <Change now={now} before={before} of={of} />}
    </>
  )
}

export function Blank({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="grid place-items-center gap-4 px-6 py-16 text-center"><h2 className="text-[16px] font-semibold">{title}</h2>{children}</div>
}

/** The same foot as Briefs, so a long list ends the same way everywhere. */
export function Foot({ total, page, size, set }: { total: number; page: number; size: number; set: (page: number) => void }) {
  const pages = Math.ceil(total / size)
  if (pages < 2) return null
  // On a phone the buttons are at the end of a card that scrolls (ListTools), and the next page starts at its top.
  const go = (e: MouseEvent<HTMLElement>, to: number) => {
    e.currentTarget.closest('.list-card')?.scrollTo({ top: 0 })
    set(to)
  }
  const step = 'grid size-7 place-items-center max-sm:size-10 rounded-md hover:bg-accent disabled:opacity-40'
  return (
    <div className="flex flex-none flex-wrap items-center justify-between gap-2 border-t px-6 py-2.5 text-[12.5px] text-muted-foreground max-sm:px-4">
      <span className="tabular-nums">{count((page - 1) * size + 1)} to {count(Math.min(page * size, total))} of {count(total)}</span>
      <span className="flex items-center gap-1 max-sm:gap-2">
        <button aria-label="Previous page" disabled={page <= 1} onClick={(e) => go(e, page - 1)} className={step}><ChevronLeft className="size-4" /></button>
        <span className="px-1 tabular-nums">Page {page} of {pages}</span>
        <button aria-label="Next page" disabled={page >= pages} onClick={(e) => go(e, page + 1)} className={step}><ChevronRight className="size-4" /></button>
      </span>
    </div>
  )
}
