// What a site's Search Console figures say (decision 0072): its last 28 days, and the addresses
// Google shows that match none of its pages.
import { useState } from 'react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import type { SearchFigures, UnmatchedAddresses } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const PAGE = 50
const number = (n: number) => n.toLocaleString('en-AU')
const count = (n: number, one: string) => `${number(n)} ${one}${n === 1 ? '' : 's'}`
const day = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })

const WHY: Record<UnmatchedAddresses['rows'][number]['why'], string> = {
  'not-yet': 'Gets clicks, so it joins the pages the next time pages are found or figures imported',
  'no-clicks': 'No clicks, so it isn’t added as a page',
  'left-out': 'Left out by this site’s path rules',
  'leads-elsewhere': 'Now leads to a page outside this site',
  'not-a-page': 'Not a web address',
}

/** `held` changes when the figures may have, so they are asked for again. */
export function SiteSearchFigures({ siteId, held, joining }: { siteId: string; held: string; joining: boolean }) {
  const [open, setOpen] = useState(false)
  const [offset, setOffset] = useState(0)
  const figures = useLoad(() => api.get<SearchFigures>(`/sites/${siteId}/search-console/figures`), [siteId, held])
  const unmatched = useLoad(() => api.get<UnmatchedAddresses>(`/sites/${siteId}/search-console/unmatched?offset=${offset}`), [siteId, held, offset])
  const found = unmatched.data
  // Fewer than before, so this page of them is past the end.
  if (found && !unmatched.loading && offset > 0 && found.rows.length === 0) setOffset(0)
  const problem = figures.error ?? unmatched.error
  return (
    <>
      {joining && <p className="text-[12.5px] text-muted-foreground" aria-live="polite">Matching figures to pages…</p>}
      {problem && <Notice tone="over">{problem.message}</Notice>}
      {figures.data?.last && figures.data.first && (
        <div className="box px-3 py-2.5">
          <div className="font-medium tabular-nums">{count(figures.data.clicks, 'click')} · {count(figures.data.impressions, 'impression')}</div>
          <p className="text-[12.5px] text-muted-foreground">28 days of figures, {day(figures.data.first)} to {day(figures.data.last)}</p>
        </div>
      )}
      {found && found.total > 0 && (
        <div>
          <button type="button" className="underline underline-offset-2" aria-expanded={open} onClick={() => setOpen(!open)}>
            {found.total === 1 ? '1 address matches' : `${number(found.total)} addresses match`} no page
          </button>
          {open && (
            <div className="mt-2 space-y-2">
              <ul className="box max-h-[40vh] divide-y overflow-y-auto" aria-label="Addresses that match no page">
                {found.rows.map((r) => (
                  <li key={r.address} className="px-3 py-2">
                    <div className="wrap-anywhere">{r.address}</div>
                    <p className="text-[12.5px] text-muted-foreground tabular-nums">
                      {count(r.clicks, 'click')} · {count(r.impressions, 'impression')} · position {r.position}
                    </p>
                    <p className="text-[12.5px] text-muted-foreground">{WHY[r.why]}</p>
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted-foreground">
                <span className="mr-auto">Over the last 90 days of figures, most clicks first</span>
                {offset > 0 && <button type="button" className="btn" disabled={unmatched.loading} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>}
                {offset + PAGE < found.total && <button type="button" className="btn" disabled={unmatched.loading} onClick={() => setOffset(offset + PAGE)}>Next</button>}
              </div>
            </div>
          )}
        </div>
      )}
      {found && found.outside > 0 && (
        <p className="text-[12.5px] text-muted-foreground">
          These properties also hold {number(found.outside)} {found.outside === 1 ? 'address' : 'addresses'} outside what this site covers, not counted here.
        </p>
      )}
    </>
  )
}
