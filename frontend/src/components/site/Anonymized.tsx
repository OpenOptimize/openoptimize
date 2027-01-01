// The searches Google counts and doesn't name, over time and by page (docs/decisions/0163).
import { useState } from 'react'
import { api } from '@/lib/api'
import { count, MEASURES, plural, shortAddress } from '@/lib/sites'
import type { AnonymizedAmount, AnonymizedQueries, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Lines } from './Lines'

type Of = 'clicks' | 'impressions'
const anonymizedOf = (amount: AnonymizedAmount, of: Of) => amount[`anonymized_${of}`]
/** Out of 100, or null when there is nothing for it to be a share of. */
const share = (amount: AnonymizedAmount | null, of: Of) => (amount && amount[of] > 0 ? (anonymizedOf(amount, of) / amount[of]) * 100 : null)
const said = (n: number | null) => (n === null ? '–' : n > 0 && n < 1 ? 'under 1%' : n < 100 && n > 99 ? 'over 99%' : `${Math.round(n)}%`)

export function Anonymized({ site, asked, show, fed }: { site: Site; asked: string; /** Goes up as an import brings days in. */ fed: number; /** Not while filters it would replace are on their way. */ show?: (address: string) => void }) {
  const [of, setOf] = useState<Of>('clicks')
  const { data, error, fresh, reload } = useLoad(() => api.get<AnonymizedQueries>(`/sites/${site.id}/performance/anonymized?${asked}&of=${of}`), [asked, of, fed])
  const now = data?.now ?? null
  const part = share(now, of)
  const before = share(data?.before ?? null, of)
  const things = MEASURES[of].toLowerCase()
  const out = data ? [
    data.days_missing > 0 && `${plural(data.days_missing, 'day')} not fully imported`,
    data.days_cut > 0 && `${plural(data.days_cut, 'day')} for which Google gave only the top rows`,
  ].filter((x) => typeof x === 'string') : []
  return (
    <div className="space-y-4 px-6 pb-6 max-sm:px-4">
      <span role="group" aria-label="Figure" className="seg">{(['clicks', 'impressions'] as const).map((m) => <button key={m} aria-pressed={of === m} className="max-sm:h-9!" onClick={() => setOf(m)}>{MEASURES[m]}</button>)}</span>
      {error ? <div className="flex items-center gap-3"><span>{error.message}</span><button className="btn" onClick={() => void reload()}>Try again</button></div>
        : !data ? <p className="text-muted-foreground">Loading…</p>
          : !now ? <p className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>{data.why}</p>
            : (
              <div className={`grid gap-4 @min-[900px]:grid-cols-2 ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
                <section aria-label="Anonymized queries" className="min-w-0 rounded-[12px] border p-4">
                  <h3 className="font-semibold">Anonymized queries</h3>
                  <p className="mt-1 text-[12.5px] text-muted-foreground">Google counts rare searches in the totals but doesn’t name them, to protect people’s privacy.</p>
                  <p className="mt-3"><b className="text-[22px] font-semibold tabular-nums">{said(part)}</b> <span className="text-muted-foreground">of {things}, {count(anonymizedOf(now, of))} of {count(now[of])}{before !== null && `. It was ${said(before)} before`}</span></p>
                  {part !== null && <p className="mb-3 mt-1 text-[12.5px] text-muted-foreground">Lists of queries and filters on them cover the other {part < 1 || part > 99 ? said(100 - part) : `${100 - Math.round(part)}%`}.{data.counted === 'page' && ' Counted by page, so a search that showed two pages counts for each.'}</p>}
                  <Lines of="ctr" label={`Share of ${things} anonymized`} days={data.points} format={said} gap={(n) => (data.points[n]?.now ? `No ${things}` : '')} lines={[{ name: 'Anonymized', color: 'var(--brand)', values: data.points.map((p) => share(p.now, of)) }]} />
                  {out.length > 0 && <p className="mt-3 text-[12.5px] text-muted-foreground">Measured on {data.days} of {plural(data.days_asked, 'day')}. Left out: {out.join(' and ')}.</p>}
                </section>
                <section aria-label="Pages with the most anonymized" className="min-w-0 rounded-[12px] border p-4">
                  <h3 className="font-semibold">Pages with the most anonymized</h3>
                  {data.pages.length === 0 ? <p className="mt-3 text-muted-foreground">{data.pages_days ? `No page has anonymized ${things}.` : data.pages_why}</p> : (
                    <>
                      <div className="mt-2 max-h-[420px] overflow-y-auto">
                        <table className="ev-table table-fixed">
                          <thead><tr><th scope="col">Page</th><th scope="col" className="n w-24">Anonymized</th><th scope="col" className="n w-20">Share</th></tr></thead>
                          <tbody>{data.pages.map((p) => (
                            <tr key={p.address}>
                              <td><button className="block w-full truncate text-left hover:underline" title={p.address} disabled={!show} onClick={() => show?.(p.address)}>{shortAddress(p.address, site.home)}</button></td>
                              <td className="n">{count(anonymizedOf(p, of))}</td>
                              <td className="n">{said(share(p, of))}</td>
                            </tr>
                          ))}</tbody>
                        </table>
                      </div>
                      {(data.pages_total > data.pages.length || data.pages_days < data.days_asked) && <p className="mt-3 text-[12.5px] text-muted-foreground">{[data.pages_total > data.pages.length && `The first ${data.pages.length} of ${plural(data.pages_total, 'page')}.`, data.pages_days < data.days_asked && `Measured on ${data.pages_days} of ${plural(data.days_asked, 'day')}.`].filter(Boolean).join(' ')}</p>}
                    </>
                  )}
                </section>
              </div>
            )}
    </div>
  )
}
