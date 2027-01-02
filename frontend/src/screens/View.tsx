// What someone sees from a link to a site's figures: only what the link shows (decision 0232).
import { useState, type FormEvent } from 'react'
import { Printer } from 'lucide-react'
import { useParams } from 'react-router'
import { Notice } from '@/components/Head'
import { Logo } from '@/components/Shell'
import { SiteIcons, SiteMark } from '@/components/SiteIcon'
import { Branded, BrandHead } from '@/components/view/Brand'
import { Report } from '@/components/report/Report'
import { primary, Uneven } from '@/components/site/bits'
import { Dates } from '@/components/site/Dates'
import { Input } from '@/components/ui/input'
import { Chart } from '@/components/view/Chart'
import { narrowedTo } from '@/components/view/narrowed'
import type { Part } from '@/components/view/part'
import { Table } from '@/components/view/Table'
import { api, ApiError } from '@/lib/api'
import { evenly } from '@/lib/days'
import { useAddress, useTitle } from '@/lib/page'
import { Centered } from '@/lib/session'
import { daysName } from '@/lib/sites'
import type { ReportSeen, SharedView, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

/** What draws each kind of screen that `backend/sharing/screens.py` offers. */
const PARTS: Record<string, (part: Part) => React.ReactNode> = { chart: Chart, table: Table }
const HOME = 'https://github.com/OpenOptimize/openoptimize'

export function View() {
  const { token = '' } = useParams()
  return <Opened key={token} from={`/view/${token}`} />
}

function Opened({ from }: { from: string }) {
  const [params, change] = useAddress()
  const chosen = new URLSearchParams()
  for (const key of ['range', 'compare']) if (params.get(key)) chosen.set(key, params.get(key)!)
  const dates = chosen.toString()
  const { data, error, fresh, reload } = useLoad(() => api.get<SharedView>(`${from}?${dates}`), [from, dates])
  useTitle(data?.site ? `${data.site} on Google` : 'Shared report')
  // A list or a chart asked for the new dates must not be drawn under the old ones.
  const [shown, setShown] = useState('')
  if (fresh && shown !== dates) setShown(dates)

  if (!data) return <Page mark={false}><Centered>{error ? (error.status === 404 ? 'This link is no longer active. Ask the person who sent it for a new one.' : error.message) : 'Loading…'}</Centered></Page>
  if (data.locked) return <Page mark={false}><Unlock from={from} opened={reload} /></Page>
  if (data.report) return <OpenReport from={from} />
  // The picker leaves the app's usual dates out. The link has its own, so they are named here.
  const search = data.dates && searchOf(data)
  const tables = data.screens.filter((s) => s.kind === 'table')
  const list = tables.find((s) => s.id === params.get('list')) ?? tables[0]
  const about = narrowedTo(data)
  const draw = (id: string, kind: string) => {
    const Drawn = PARTS[kind]
    return Drawn && <Drawn key={id} view={data} id={id} from={from} dates={shown} />
  }
  return (
    <SiteIcons from={`${from}/site-icons`}>
      <Page mark={data.mark}><Branded brand={data.brand}>
        <BrandHead brand={data.brand} />
        <Uneven value={!!data.before && !evenly({ period: data.period, before: data.before } as SiteSearch)}>
          <header className="flex flex-wrap items-center gap-x-4 gap-y-3">
            <SiteMark site={{ name: data.site, home: data.home }} size={36} />
            <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-52px)]">
              <h1 className="truncate text-[20px] font-bold leading-tight tracking-[-0.02em]">{data.site}</h1>
              <p className="truncate text-muted-foreground">Google Search{about.length > 0 && `: ${about.join(', ')}`}</p>
            </div>
            {search ? <Dates search={search} asked={new URLSearchParams({ range: params.get('range') || search.range, compare: params.get('compare') || search.compare || 'none' })} change={({ range, compare }) => change({ range: range || '28', compare: compare || 'previous', page: '' })} />
              : data.period && <p className="text-right tabular-nums max-sm:w-full max-sm:text-left"><span className="block font-medium">{daysName(data.period.start, data.period.end)}</span>{data.before && <span className="block text-[12.5px] text-muted-foreground">compared with {daysName(data.before.start, data.before.end)}</span>}</p>}
          </header>
          {error && <Notice tone="over">{error.message}</Notice>}
          {!data.period ? <Notice>There is no data for these dates.</Notice> : (
            <>
              {data.screens.filter((s) => s.kind !== 'table').map((s) => draw(s.id, s.kind))}
              {list && (
                <section aria-label={list.name} className="space-y-3">
                  {tables.length > 1 ? (
                    <div className="max-w-full overflow-x-auto"><span role="group" aria-label="List" className="seg">{tables.map((s) => <button key={s.id} aria-pressed={s === list} className="max-sm:h-9!" onClick={() => change({ list: s === tables[0] ? '' : s.id, q: '', sort: '', direction: '', page: '' })}>{s.name}</button>)}</span></div>
                  ) : <h2 className="text-[16px] font-semibold">{list.name}</h2>}
                  {draw(list.id, list.kind)}
                </section>
              )}
            </>
          )}
        </Uneven>
      </Branded></Page>
    </SiteIcons>
  )
}

function OpenReport({ from }: { from: string }) {
  const { data, error } = useLoad(() => api.get<ReportSeen>(`${from}/report`), [from])
  useTitle(data?.title ?? 'Shared report')
  if (!data) return <Page mark={false}><Centered>{error ? error.message : 'Loading…'}</Centered></Page>
  return (
    <SiteIcons from={`${from}/site-icons`}>
      <Page mark={data.mark} narrow>
        <button type="button" data-not-printed className="btn -mb-1 self-end max-sm:h-10" onClick={() => window.print()}><Printer aria-hidden className="size-3.5" />Print or save as PDF</button>
        <Report said={data} />
      </Page>
    </SiteIcons>
  )
}

function Page({ mark, narrow = false, children }: { mark: boolean; narrow?: boolean; children: React.ReactNode }) {
  return (
    <div className="flex h-full flex-col p-2 text-[13.5px]">
      <main className="card flex min-h-0 flex-1 flex-col overflow-auto">
        <div className={`@container mx-auto flex w-full ${narrow ? 'max-w-[860px]' : 'max-w-[1080px]'} flex-1 flex-col gap-5 px-6 py-6 max-sm:px-4 max-sm:py-4 print:p-0`}>
          {children}
          {mark && <a href={HOME} target="_blank" rel="noreferrer" className="mx-auto mt-auto flex items-center gap-1.5 pt-6 text-[12.5px] text-muted-foreground hover:text-foreground">Made with <Logo size={14} /></a>}
        </div>
      </main>
    </div>
  )
}

/** The dates as the app's own picker takes them. */
const searchOf = ({ period, before, dates }: SharedView): SiteSearch => ({
  state: 'ready', importing: false, days_done: 0, days_total: 0, problem: '', missing: null, partial: false, ...dates!, period, before,
})

function Unlock({ from, opened }: { from: string; opened: () => Promise<boolean> }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.post(`${from}/unlock`, { password })
      await opened()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t check the password. Try again.')
    }
    setBusy(false)
  }
  return (
    <form onSubmit={(e) => void send(e)} className="m-auto grid w-full max-w-[320px] gap-3">
      <h1 className="text-[16px] font-semibold">This link has a password</h1>
      <Input type="password" aria-label="Password" autoFocus autoComplete="off" value={password} maxLength={128} onChange={(e) => setPassword(e.target.value)} className="h-9 max-sm:h-10" />
      {error && <Notice tone="over">{error}</Notice>}
      <button disabled={busy || !password} className={primary}>Open</button>
    </form>
  )
}
