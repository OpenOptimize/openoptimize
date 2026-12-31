// The sites to look at first, above the list of all of them (docs/decisions/0222).
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { CircleHelp, TriangleAlert } from 'lucide-react'
import { SiteMark } from '@/components/SiteIcon'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { fallOf, reasonOf, some, toPage, toSite } from '@/lib/attention'
import { shortAddress } from '@/lib/sites'
import type { Attention, Site } from '@/lib/types'

const FIRST = 3

export function NeedsAttention({ found, sites }: { found: Attention; sites: Site[] }) {
  const [all, setAll] = useState(false)
  const site = (id: string) => sites.find((s) => s.id === id)
  const names = (ids: string[]) => ids.flatMap((id) => site(id)?.name ?? [])
  const items: { key: string; mark: ReactNode; line: ReactNode; why: ReactNode }[] = [
    ...found.problems.map(({ said, sites: held }) => ({
      key: said,
      mark: <TriangleAlert aria-hidden className="size-[18px] text-over" />,
      line: <><span className="font-medium" title={names(held).join(', ')}>{some(names(held))}</span>: <Link to="/settings/sites" className="font-medium text-over underline underline-offset-2">no new figures</Link></>,
      why: said,
    })),
    ...found.falls.flatMap((fall) => {
      const own = site(fall.site_id)
      if (!own) return []
      return [{
        key: own.id,
        mark: <SiteMark site={own} size={20} />,
        line: <><Link to={toSite(fall)} className="font-medium hover:underline">{own.name}</Link> <span className="whitespace-nowrap font-medium text-over">{fallOf(fall)}</span></>,
        why: (
          <>
            {reasonOf(fall)}.
            {fall.page && <> Most on <Link to={toPage(fall)} title={fall.page.address} className="underline underline-offset-2 hover:text-foreground">{shortAddress(fall.page.address, own.home)}</Link>: {fall.page.clicks.toLocaleString('en-AU')} fewer.</>}
            {!!fall.last_year && <> It fell {fall.last_year}% at this time last year.</>}
          </>
        ),
      }]
    }),
  ]
  if (!items.length) return null
  return (
    <section aria-label="Needs attention" className="rounded-[12px] border px-4 pb-1 pt-3">
      <h2 className="flex items-center gap-2 font-semibold">Needs attention<span className="font-normal text-muted-foreground">last 28 days</span><How seasonal={names(found.seasonal)} /></h2>
      <ul className="divide-y">
        {items.slice(0, all ? undefined : FIRST).map((item) => (
          <li key={item.key} className="flex items-start gap-2.5 py-2.5">
            <span className="mt-px flex w-5 flex-none justify-center">{item.mark}</span>
            <span className="min-w-0"><span className="block wrap-anywhere">{item.line}</span><span className="block wrap-anywhere text-[12.5px] text-muted-foreground">{item.why}</span></span>
          </li>
        ))}
      </ul>
      {items.length > FIRST && <button type="button" aria-expanded={all} className="mb-2 text-[12.5px] text-muted-foreground underline underline-offset-2 hover:text-foreground max-sm:min-h-10" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${items.length}`}</button>}
    </section>
  )
}

function How({ seasonal }: { seasonal: string[] }) {
  return (
    <Popover>
      <PopoverTrigger render={<button type="button" aria-label="How this is worked out" title="How this is worked out" className="tool tool-touch ml-auto inline-grid" />}><CircleHelp className="size-4" /></PopoverTrigger>
      <PopoverContent align="end" className="w-[min(340px,calc(100vw-2rem))] gap-2 p-3.5 text-[13px]">
        <p>First, sites whose figures stopped coming in. Then those that lost at least 30 clicks and 20% against the 28 days before, most clicks first.</p>
        <p>If a site also fell at this time last year, only what it lost beyond that counts. Without last year’s figures, a fall could be the season.</p>
        {seasonal.length > 0 && <p>Left out, as they fell at this time last year too, and by little more now: {some(seasonal, 5)}.</p>}
      </PopoverContent>
    </Popover>
  )
}
