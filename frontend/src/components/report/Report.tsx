// A report as it is read: by the people here, by whoever has a link to it, and on paper (decision 0233).
import { useEffect, type ReactNode } from 'react'
import { Notice } from '@/components/Head'
import { SiteMark } from '@/components/SiteIcon'
import { Change, Figure, Uneven } from '@/components/site/bits'
import { Branded, BrandHead } from '@/components/view/Brand'
import { Notes, PageName, RowName } from '@/components/view/bits'
import { Drawn } from '@/components/view/Chart'
import { narrowedTo } from '@/components/view/narrowed'
import { whole } from '@/components/view/part'
import { evenly } from '@/lib/days'
import { useNarrow } from '@/lib/page'
import { LISTS, WIDTHS } from '@/lib/performance'
import { count, dayName, daysName, MEASURES, shown, valueOf } from '@/lib/sites'
import type { PerformanceList, ReportPart, ReportSeen, SharedChart, SharedPublished, SharedTable, SharedTotals, SiteSearch } from '@/lib/types'

type Drawing = { said: ReportSeen; part: ReportPart; phone: boolean }

/** What draws each kind of section that `backend/sharing/sections.py` offers. */
const DRAWS: Record<string, (d: Drawing) => ReactNode> = { totals: Totals, chart: ChartPart, table: List, published: Published, notes: Written }

export function Report({ said }: { said: ReportSeen }) {
  const phone = useNarrow(640)
  useLightOnPaper()
  const about = narrowedTo(said)
  return (
    <Uneven value={!!said.before && !evenly({ period: said.period, before: said.before } as SiteSearch)}>
      <Branded brand={said.brand}><article className="space-y-7">
        <BrandHead brand={said.brand} />
        <header className="flex flex-wrap items-start gap-x-4 gap-y-3 border-b pb-5">
          <SiteMark site={{ name: said.site, home: said.home }} size={40} />
          <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-56px)]">
            <h1 className="text-[24px] font-bold leading-tight tracking-[-0.03em] wrap-anywhere">{said.title}</h1>
            <p className="mt-0.5 text-muted-foreground wrap-anywhere">{said.site} on Google Search{about.length > 0 && `: ${about.join(', ')}`}</p>
          </div>
          {said.period && (
            <p className="text-right tabular-nums max-sm:w-full max-sm:text-left">
              <span className="block font-medium">{daysName(said.period.start, said.period.end)}</span>
              {said.before && <span className="block text-[12.5px] text-muted-foreground">compared with {daysName(said.before.start, said.before.end)}</span>}
            </p>
          )}
        </header>
        {!said.period && <Notice>There are no figures for these dates.</Notice>}
        {said.sections.map((part, n) => {
          const Draw = DRAWS[part.draws]
          return Draw && (
            <section key={n} aria-label={part.heading} data-part={part.draws}>
              <h2 className="mb-3 text-[16px] font-semibold wrap-anywhere">{part.heading}</h2>
              <Draw said={said} part={part} phone={phone} />
            </section>
          )
        })}
        {said.kept && <p className="text-[12.5px] text-muted-foreground">Figures as they were on {dayName(dayHere(said.kept), true)}.</p>}
      </article></Branded>
    </Uneven>
  )
}

function Totals({ said, part }: Drawing) {
  const { now, before, absent, notes } = part.answer as SharedTotals
  if (absent || !now) return <Notice>{notes.join(' ')}</Notice>
  return (
    <div className="space-y-2">
      <dl className={`grid overflow-hidden rounded-[12px] border ${said.measures.length === 1 ? '' : said.measures.length === 3 ? 'grid-cols-3 max-sm:grid-cols-1' : said.measures.length === 2 ? 'grid-cols-2' : 'grid-cols-2 sm:grid-cols-4'}`}>
        {said.measures.map((m) => (
          <div key={m} className="-mb-px -mr-px border-b border-r px-4 py-3">
            <dt className="text-[12.5px] font-medium text-muted-foreground">{MEASURES[m]}</dt>
            <dd className="mt-1 flex flex-wrap items-baseline gap-x-2">
              <span className="text-[26px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{shown(valueOf(whole(now), m), m)}</span>
              {before && <Change now={whole(now)} before={whole(before)} of={m} />}
            </dd>
          </div>
        ))}
      </dl>
      <Notes notes={notes} />
    </div>
  )
}

function ChartPart({ said, part, phone }: Drawing) {
  return <Drawn view={said} data={part.answer as SharedChart} title={part.heading} hidden="Google Search performance" phone={phone} />
}

function List({ said, part, phone }: Drawing) {
  const data = part.answer as SharedTable
  const by = part.list as PerformanceList
  if (data.absent) return <Notice>{data.notes.join(' ')}</Notice>
  if (!data.rows.length) return <p className="text-muted-foreground">None for these dates.</p>
  return (
    <div className="space-y-2">
      {phone ? (
        <ul className="divide-y">
          {data.rows.map((row) => (
            <li key={row.name} className="py-2.5">
              <RowName by={by} row={row} home={said.home} />
              <span className="mt-0.5 flex flex-wrap gap-x-3 text-[12.5px] tabular-nums text-muted-foreground">
                {said.measures.map((m) => <span key={m}>{MEASURES[m]} {shown(valueOf(whole(row.now), m), m)} {row.before && <Change now={whole(row.now)} before={whole(row.before)} of={m} />}</span>)}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <table className="w-full table-fixed text-left">
          <colgroup><col />{said.measures.map((m) => <col key={m} style={{ width: WIDTHS[m] }} />)}</colgroup>
          <thead className="border-b text-[12.5px] text-muted-foreground"><tr><th scope="col" className="py-2 pr-3 font-medium">{LISTS[by].one}</th>{said.measures.map((m) => <th key={m} scope="col" className="py-2 pl-3 text-right font-medium">{MEASURES[m]}</th>)}</tr></thead>
          <tbody>
            {data.rows.map((row) => (
              <tr key={row.name} className="border-b align-top last:border-b-0">
                <td className="py-2 pr-3"><RowName by={by} row={row} home={said.home} /></td>
                {said.measures.map((m) => <td key={m} className="py-2 pl-3 text-right tabular-nums"><Figure now={whole(row.now)} before={whole(row.before)} of={m} /></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <Notes notes={[...(data.total > data.rows.length ? [`The first ${count(data.rows.length)} of ${count(data.total)}.`] : []), ...data.notes]} />
    </div>
  )
}

function Published({ said, part }: Drawing) {
  const { rows, total, notes } = part.answer as SharedPublished
  return (
    <div className="space-y-2">
      {rows.length === 0 ? <p className="text-muted-foreground">Nothing for these dates.</p> : (
        <ul className="divide-y">
          {rows.map((row) => (
            <li key={row.address} className="flex items-start gap-4 py-2.5">
              <div className="min-w-0 flex-1"><PageName title={row.title} address={row.address} home={said.home} /></div>
              <span className="flex-none text-right tabular-nums text-muted-foreground">{row.updated ? 'Updated' : 'Published'} {dayName(row.day)}</span>
            </li>
          ))}
        </ul>
      )}
      <Notes notes={[...(total > rows.length ? [`The newest ${count(rows.length)} of ${count(total)}.`] : []), ...notes]} />
    </div>
  )
}

/** Plain text, with the line breaks it was written with. Never read as HTML. */
function Written({ part }: Drawing) {
  return <p className="max-w-[72ch] whitespace-pre-wrap leading-relaxed wrap-anywhere">{part.text}</p>
}

/** The day it was where this is read. */
const dayHere = (iso: string) => {
  const at = new Date(iso)
  return [at.getFullYear(), String(at.getMonth() + 1).padStart(2, '0'), String(at.getDate()).padStart(2, '0')].join('-')
}

/** Paper is white, whatever the screen is set to. */
function useLightOnPaper() {
  useEffect(() => {
    const root = document.documentElement
    let was: string | undefined
    const before = () => { was = root.dataset.theme; root.dataset.theme = 'light' }
    const after = () => { if (was !== undefined) root.dataset.theme = was; was = undefined }
    window.addEventListener('beforeprint', before)
    window.addEventListener('afterprint', after)
    return () => {
      after()
      window.removeEventListener('beforeprint', before)
      window.removeEventListener('afterprint', after)
    }
  }, [])
}
