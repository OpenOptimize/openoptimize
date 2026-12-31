// One alert beside the list: what changed, day by day, and the pages or searches behind it.
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { CircleHelp, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Marked, MarksBar } from '@/components/site/Marks'
import { NextStep, OptimizeDialog, titleOf } from '@/components/site/Optimize'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { api } from '@/lib/api'
import { count, dayName, shortAddress } from '@/lib/sites'
import type { AlertDetail, AlertItem, AlertSeries, Site, SitePageRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Actions, beganOn, Level, Moved, when, type Mark } from './bits'
import { AlertChart } from './Chart'

const FIRST = 10

export function AlertPanel({ id, sites, one, changed, over, busy, problem, mark, close }: { id: string; sites: Site[]; one: boolean; changed: number; over: boolean; busy: boolean; /** Why marking it failed, for when this covers the list. */ problem: string; mark: Mark; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  // Also after marking it, which takes away the button that was used.
  useEffect(() => closer.current?.focus({ preventScroll: true }), [id, changed])
  const { data, error, fresh, reload } = useLoad(() => api.get<AlertDetail>(`/alerts/${id}`), [id, changed])
  const alert = data?.id === id ? data : null
  const site = sites.find((s) => s.id === alert?.site)
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={alert ? `Details for ${alert.title}` : 'Alert'}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(480px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[440px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <div className="min-w-0 flex-1">
            <h2 className="wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{alert?.title ?? 'Alert'}</h2>
            {alert && <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px] text-muted-foreground"><Level of={alert.severity} /><span>{when(alert)}</span>{!one && site && <span>{site.name}</span>}</p>}
          </div>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className={`space-y-6 px-5 pb-6 ${alert && !fresh ? 'opacity-60' : ''}`}>
          {error && <Notice tone="over">{error.message}{error.status !== 404 && <button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button>}</Notice>}
          {!alert && !error && <p className="text-muted-foreground">Loading…</p>}
          {alert && !error && (
            <>
              {over && problem && <Notice tone="over">{problem}</Notice>}
              <div className="flex flex-wrap gap-2"><Actions status={alert.status} over={alert.over} busy={busy} mark={mark} /></div>
              <div className="space-y-2">
                <p className="wrap-anywhere">{alert.what} <About alert={alert} /></p>
                {alert.returned > 0 && <p className="text-[12.5px] text-muted-foreground">{alert.returned === 1 ? 'It was over once and came back.' : `It was over ${count(alert.returned)} times and came back.`}</p>}
              </div>
              {alert.figures.some((f) => f.before !== null) && (
                <dl className="flex flex-wrap gap-x-8 gap-y-3">
                  {alert.figures.filter((f) => f.before !== null).map((f) => <div key={f.name}><dt className="text-[12.5px] text-muted-foreground">{f.name}</dt><dd className="text-[15px] font-semibold text-muted-foreground"><Moved of={f} /></dd></div>)}
                </dl>
              )}
              {alert.series && <Series series={alert.series} began={beganOn(alert)} site={site} />}
              {alert.items.length > 0 && <Behind key={alert.id} alert={alert} site={site} />}
              <p className="text-[12.5px] text-muted-foreground">
                {alert.day && !alert.over && <>Last found in the figures for {dayName(alert.day, true)}. </>}
                {alert.check_title && <Link to={`/sites/${alert.site}/alerts?tab=settings#${alert.check}`} className="underline underline-offset-2">Change this check</Link>}
              </p>
            </>
          )}
        </div>
      </aside>
    </>
  )
}

/** Its figure by day, with what else changed. A site added since the list of them loaded has no marks here yet. */
function Series({ series, began, site }: { series: AlertSeries; began: string | null; site: Site | undefined }) {
  const chart = (
    <section aria-label={series.name}>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1"><h3 className="text-[12.5px] text-muted-foreground">{series.name} each day</h3><MarksBar className="-mr-2 max-sm:-ml-2" /></div>
      <AlertChart series={series} began={began} />
    </section>
  )
  const [first, last] = [series.points[0], series.points.at(-1)]
  return site ? <Marked site={site} days={first && last ? { start: first.day, end: last.day } : null}>{chart}</Marked> : chart
}

/** How it was worked out, and what it leaves out. */
function About({ alert }: { alert: AlertDetail }) {
  const said = [alert.about, ...alert.notes].filter(Boolean)
  const [open, setOpen] = useState(false)
  if (!said.length) return null
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger render={<button type="button" aria-label={`How this was worked out. ${said.join(' ')}`} onClick={() => setOpen(true)} className="inline-grid size-5 place-items-center rounded-md align-[-4px] text-muted-foreground hover:text-foreground" />}><CircleHelp aria-hidden className="size-3.5" /></TooltipTrigger>
      <TooltipContent className="space-y-1.5">{said.map((s) => <p key={s}>{s}</p>)}</TooltipContent>
    </Tooltip>
  )
}

/** As it is stored, which is what Pages looks in. */
const pathOf = (address: string) => address.replace(/^https?:\/\/[^/]+/i, '') || '/'

const HEADS: Record<AlertItem['kind'], string> = { page: 'Pages', search: 'Searches', other: 'Behind it' }

function Behind({ alert, site }: { alert: AlertDetail; site: Site | undefined }) {
  const [all, setAll] = useState(false)
  const [optimizing, setOptimizing] = useState<SitePageRow | null>(null)
  const shown = all ? alert.items : alert.items.slice(0, FIRST)
  const named = (item: AlertItem) => {
    const address = site && item.kind === 'page' ? shortAddress(item.name, site.home) : item.name
    return { address, title: item.page ? titleOf(item.page, address) : address }
  }
  return (
    <section>
      <h3 className="mb-1 font-medium">{HEADS[alert.items[0]!.kind]} {alert.items_total > 1 && <span className="font-normal tabular-nums text-muted-foreground">{count(alert.items_total)}</span>}</h3>
      <ul className="divide-y">
        {shown.map((item) => {
          const { address, title } = named(item)
          const to = item.page ? `/sites/${alert.site}/pages?${new URLSearchParams({ q: pathOf(item.page.address), open: item.page.id })}`
            : item.kind === 'search' ? `/sites/${alert.site}/search-console?${new URLSearchParams({ q: item.name, open: item.name })}` : ''
          const look = 'line-clamp-2 wrap-anywhere font-medium'
          return (
            <li key={`${item.kind}:${item.name}`} className="flex items-center gap-3 py-2.5">
              <span className="min-w-0 flex-1">
                {to ? <Link to={to} className={`${look} hover:underline`}>{title}</Link> : <span className={look}>{title}</span>}
                {item.page?.title && <span title={item.name} className="block truncate text-[12.5px] text-muted-foreground">{address}</span>}
                {item.figures.length > 0 && <span className="flex flex-wrap gap-x-3 text-[12.5px] text-muted-foreground">{item.figures.map((f) => <Moved key={f.name} of={f} named />)}</span>}
              </span>
              {item.page && <NextStep row={item.page} title={title} onOptimize={() => setOptimizing(item.page)} />}
            </li>
          )
        })}
      </ul>
      {!all && alert.items.length > FIRST && <button className="btn mt-2 max-sm:h-10" onClick={() => setAll(true)}>Show {alert.items_total > alert.items.length ? `the first ${count(alert.items.length)}` : `all ${count(alert.items.length)}`}</button>}
      {optimizing && site && <OptimizeDialog site={site} row={optimizing} title={titleOf(optimizing, shortAddress(optimizing.address, site.home))} cost={alert.cost} paid={alert.cost_paid} close={() => setOptimizing(null)} />}
    </section>
  )
}
