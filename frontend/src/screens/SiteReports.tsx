// Reports put together for one site: the list, one as it is read, and the builder (decision 0233).
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, Pencil, Plus, Printer, Share2, Trash2, X } from 'lucide-react'
import { Link, Navigate, useBlocker, useLocation, useNavigate, useParams } from 'react-router'
import { Notice } from '@/components/Head'
import { Report } from '@/components/report/Report'
import { AboutFields, kindOf, lacks, startOf, Tick, tidy } from '@/components/site/AboutFields'
import { Blank, Pick, primary, SiteHead } from '@/components/site/bits'
import { LinkDialog, type Start } from '@/components/site/ShareSite'
import { WithSite } from '@/components/site/WithSite'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { ago } from '@/lib/format'
import { plural } from '@/lib/sites'
import type { About, ReportSection, ReportSeen, ReportSetup, Site, SiteReport, SiteReports as Listed } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const said = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const home = (site: Site) => `/sites/${site.id}/site-reports`

function Frame({ site, title, side, children }: { site: Site; title: string; side?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="card flex h-full flex-col overflow-hidden text-[13.5px]">
      <div data-not-printed><SiteHead site={site} title={title}>{side}</SiteHead></div>
      <div className="min-h-0 flex-1 overflow-auto px-6 pb-8 max-sm:px-4 print:p-0">{children}</div>
    </div>
  )
}

const Failed = ({ error, reload }: { error: ApiError | null; reload: () => Promise<boolean> }) => error
  ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
  : <p className="text-muted-foreground">Loading…</p>

export const SiteReports = () => <WithSite>{(site) => <Reports key={site.id} site={site} />}</WithSite>

function Reports({ site }: { site: Site }) {
  const { data, error, reload } = useLoad(() => api.get<Listed>(`/sites/${site.id}/site-reports`), [site.id])
  const add = <Link to={`${home(site)}/new`} className={primary}><Plus aria-hidden className="size-3.5" />Build a report</Link>
  return (
    <Frame site={site} title="Built reports" side={data && data.reports.length > 0 && add}>
      {!data ? <Failed error={error} reload={reload} />
        : data.reports.length === 0 ? <Blank title="No reports yet"><p className="max-w-[44ch] text-muted-foreground">Put figures, lists and your own notes on one page, then send it as a link or save it as a PDF.</p>{add}</Blank>
        : (
          <ul className="divide-y">
            {data.reports.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
                <Link to={`${home(site)}/${r.id}`} className="min-w-0 flex-1 truncate font-medium hover:underline max-sm:basis-full">{r.title}</Link>
                <span className="tag" title={r.fixed ? 'Its figures stay as they were' : 'Its figures follow the dates'}>{r.fixed ? 'Fixed' : 'Live'}</span>
                <span className="w-[80px] text-muted-foreground">{r.links ? plural(r.links, 'link') : 'Not shared'}</span>
                <span className="text-muted-foreground sm:w-[180px] sm:text-right">{ago(r.updated)}{r.made_by && ` by ${r.made_by}`}</span>
              </li>
            ))}
          </ul>
        )}
    </Frame>
  )
}

type Read = { report: SiteReport; seen: ReportSeen | null; problem: string }

export const ReadSiteReport = () => {
  const { report } = useParams()
  return <WithSite>{(site) => <Reading key={report} site={site} id={report!} />}</WithSite>
}

function Reading({ site, id }: { site: Site; id: string }) {
  const { data, error, reload } = useLoad(() => api.get<Read>(`/site-reports/${id}`), [id])
  const [open, setOpen] = useState<'' | 'share' | 'delete'>('')
  if (!data) return <Frame site={site} title="Report"><Failed error={error} reload={reload} /></Frame>
  const { report, seen, problem } = data
  if (report.site_id !== site.id) return <Navigate to={`/sites/${report.site_id}/site-reports/${id}`} replace />
  return (
    <Frame site={site} title="Report" side={(
      <>
        {seen && <button type="button" className="btn max-sm:h-10" onClick={() => window.print()}><Printer aria-hidden className="size-3.5" />Print</button>}
        {report.about && <Link to={`${home(site)}/${id}/edit`} className="btn max-sm:h-10"><Pencil aria-hidden className="size-3.5" />Edit</Link>}
        <button type="button" aria-label="Delete this report" title="Delete" className="btn max-sm:h-10" onClick={() => setOpen('delete')}><Trash2 aria-hidden className="size-3.5" /></button>
        {seen && <button type="button" className={`${primary} max-sm:h-10`} onClick={() => setOpen('share')}><Share2 aria-hidden className="size-3.5" />Share</button>}
      </>
    )}>
      {seen ? <div className="mx-auto max-w-[812px] @container"><Report said={seen} /></div>
        : <Notice tone="over">{problem || (report.about ? 'This report’s figures were kept in a way this version can’t read. Edit and save it to work them out again.' : 'This report was kept in a way this version can’t read. You can delete it and build another.')}</Notice>}
      <Dialog open={open === 'share'} onOpenChange={(o) => setOpen(o ? 'share' : '')}>
        {open === 'share' && <LinkDialog site={site} report={report} saved={() => void reload()} />}
      </Dialog>
      <Dialog open={open === 'delete'} onOpenChange={(o) => setOpen(o ? 'delete' : '')}>
        {open === 'delete' && <Delete site={site} report={report} />}
      </Dialog>
    </Frame>
  )
}

function Delete({ site, report }: { site: Site; report: SiteReport }) {
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true)
    try {
      await api.delete(`/site-reports/${report.id}`)
      navigate(home(site), { replace: true })
    } catch (e) {
      setError(said(e))
      setBusy(false)
    }
  }
  return (
    <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[420px]">
      <DialogHeader className="gap-1 pr-8">
        <DialogTitle className="text-[16px] font-semibold">Delete “{report.title}”?</DialogTitle>
        <DialogDescription className="text-[13.5px]">{report.links ? `${plural(report.links, 'link')} to it will stop working. ` : ''}This can’t be undone.</DialogDescription>
      </DialogHeader>
      {error && <Notice tone="over">{error}</Notice>}
      <button type="button" disabled={busy} className="btn justify-self-start text-(--over)" onClick={() => void go()}>Delete</button>
    </DialogContent>
  )
}

export const EditSiteReport = () => {
  const { report } = useParams()
  return <WithSite>{(site) => <Editing key={report ?? 'new'} site={site} id={report} />}</WithSite>
}

function Editing({ site, id }: { site: Site; id?: string }) {
  const { data, error, reload } = useLoad(() => api.get<Listed>(`/sites/${site.id}/site-reports`), [site.id])
  const was = data?.reports.find((r) => r.id === id)
  const title = id ? 'Edit report' : 'Build a report'
  if (!data) return <Frame site={site} title={title}><Failed error={error} reload={reload} /></Frame>
  if (id && !was?.about) return <Frame site={site} title={title}><Blank title="That report isn’t here"><Link className="btn" to={home(site)}>Built reports</Link></Blank></Frame>
  return <Frame site={site} title={title}><Builder site={site} offered={data} was={was} /></Frame>
}

/** Each keeps its own key while it is moved about, so what is typed stays in its place. */
type Draft = ReportSection & { key: number }
const FIRST = ['totals', 'chart', 'queries', 'pages']
const blank = (kind: string, key: number): Draft => ({ kind, heading: '', rows: 10, text: '', key })

function Builder({ site, offered, was }: { site: Site; offered: Listed; was?: SiteReport }) {
  const navigate = useNavigate()
  const start = (useLocation().state ?? {}) as Start
  const [title, setTitle] = useState(was?.title ?? '')
  const [about, setAbout] = useState(() => startOf(offered, start, was?.about))
  const [sections, setSections] = useState<Draft[]>(() => was ? was.sections.map((s, key) => ({ ...s, key })) : FIRST.filter((id) => offered.sections.some((s) => s.id === id && s.types.includes(about.type))).map(blank))
  const [next, setNext] = useState(sections.length)
  const [fixed, setFixed] = useState(was?.fixed ?? false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const kind = kindOf(offered, about)
  const known = Object.fromEntries(offered.sections.map((s) => [s.id, s]))
  const usable = offered.sections.filter((s) => s.types.includes(kind.id))
  const changes = about.compare !== 'none' && about.measures.includes('clicks')
  const why = (s: ReportSection) => {
    const of = known[s.kind]
    return !of ? 'This is no longer in OpenOptimize, so it isn’t shown.' : !of.types.includes(kind.id) ? 'Google doesn’t give this for this search type.' : of.change && !changes ? 'This needs clicks, and dates to compare with.' : ''
  }
  // Pressing a button that then goes, or can't be pressed any more, must not lose the keyboard's place.
  const list = useRef<HTMLDivElement>(null)
  const focus = useRef<[number | null, string] | null>(null)
  useEffect(() => {
    if (!focus.current) return
    const [key, did] = focus.current
    focus.current = null
    const row = list.current?.querySelector(`[data-section="${key}"]`)
    const to = row?.querySelector<HTMLElement>(`[data-does="${did}"]:not(:disabled)`) ?? row?.querySelector<HTMLElement>('[data-does]:not(:disabled)') ?? list.current?.querySelector<HTMLElement>('[data-add] button')
    to?.focus()
  }, [sections])
  const takeOut = (n: number) => {
    focus.current = [(sections[n + 1] ?? sections[n - 1])?.key ?? null, 'out']
    setSections(sections.filter((_, at) => at !== n))
  }
  const now = JSON.stringify([title, about, sections, fixed])
  const [first] = useState(now)
  const kept = useRef(false)
  const unsaved = () => !kept.current && now !== first
  useBlocker(({ currentLocation, nextLocation }) => currentLocation.pathname !== nextLocation.pathname && unsaved() && !window.confirm('This report isn’t saved. Leave anyway?'))
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (!kept.current && now !== first) e.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [now, first])
  const put = (key: number, more: Partial<Draft>) => setSections(sections.map((s) => (s.key === key ? { ...s, ...more } : s)))
  const move = (n: number, by: number) => {
    const all = [...sections]
    focus.current = [sections[n]!.key, by < 0 ? 'up' : 'down']
    ;[all[n], all[n + by]] = [all[n + by]!, all[n]!]
    setSections(all)
  }
  const sent = tidy(about, kind, usable.some((s) => s.id === 'queries'))
  const bad = sections.find((s) => why(s))
  const missing = !title.trim() ? 'Give the report a title.' : sections.length === 0 ? 'Add at least one section.' : bad ? `Take out “${known[bad.kind]?.name ?? bad.kind}”, or change what the report is about.` : sections.some((s) => s.kind === 'notes' && !s.text.trim()) ? 'Write the note, or take it out.' : lacks(sent)

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (missing) return setError(missing)
    setBusy(true)
    setError('')
    const body: ReportSetup = { title: title.trim(), about: sent, sections: sections.map(({ key: _, ...s }) => s), fixed }
    try {
      const made = was ? await api.put<SiteReport>(`/site-reports/${was.id}`, { ...body, updated: was.updated }) : await api.post<SiteReport>(`/sites/${site.id}/site-reports`, body)
      kept.current = true
      navigate(`${home(site)}/${made.id}`, { replace: true })
    } catch (e) {
      setError(said(e))
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="grid max-w-[1000px] items-start gap-x-8 gap-y-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <div className="grid gap-4">
        <label className="grid gap-1.5">
          <span className="font-medium">Title</span>
          <Input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} placeholder="November in search" className="h-9 max-sm:h-10" />
        </label>
        <div ref={list} className="grid gap-2">
          <h2 className="font-medium">Sections</h2>
          <ol className="grid gap-2">
            {sections.map((s, n) => {
              const name = known[s.kind]?.name ?? s.kind
              const problem = why(s)
              return (
                <li key={s.key} data-section={s.key} aria-label={name} className="grid gap-2 rounded-[12px] border p-3">
                  <div className="flex items-center gap-1">
                    <span className="mr-auto min-w-0 truncate font-medium">{name}</span>
                    <button type="button" className="tool tool-touch" data-does="up" aria-label={`Move ${name} up`} disabled={n === 0} onClick={() => move(n, -1)}><ArrowUp aria-hidden className="size-4" /></button>
                    <button type="button" className="tool tool-touch" data-does="down" aria-label={`Move ${name} down`} disabled={n === sections.length - 1} onClick={() => move(n, 1)}><ArrowDown aria-hidden className="size-4" /></button>
                    <button type="button" className="tool tool-touch" data-does="out" aria-label={`Take out ${name}`} onClick={() => takeOut(n)}><X aria-hidden className="size-4" /></button>
                  </div>
                  <div className="flex gap-2">
                    <Input aria-label={`Heading for ${name}`} value={s.heading} maxLength={120} placeholder={`Heading: ${name}`} onChange={(e) => put(s.key, { heading: e.target.value })} className="h-8 min-w-0 flex-1 max-sm:h-10" />
                    {known[s.kind]?.listed && <Pick label={`Rows in ${name}`} value={String(s.rows)} set={(rows) => put(s.key, { rows: Number(rows) })} options={[...new Set([5, 10, 20, 50, s.rows])].sort((a, b) => a - b).map((r): [string, string] => [String(r), `${r} rows`])} />}
                  </div>
                  {s.kind === 'notes' && <textarea aria-label="Note" rows={5} maxLength={5000} value={s.text} onChange={(e) => put(s.key, { text: e.target.value })} placeholder="What happened, and what is next" className="w-full rounded-lg border bg-transparent px-2.5 py-2 outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50" />}
                  {problem && <Notice tone="over">{problem}</Notice>}
                </li>
              )
            })}
          </ol>
          {sections.length < 20 && (
            <div data-add role="group" aria-label="Add a section" className="flex flex-wrap gap-1.5">
              {usable.filter((s) => !s.change || changes).map((s) => <button key={s.id} type="button" className="btn max-sm:h-10" onClick={() => { setSections([...sections, blank(s.id, next)]); setNext(next + 1) }}><Plus aria-hidden className="size-3.5" />{s.name}</button>)}
            </div>
          )}
        </div>
      </div>
      <div className="grid gap-4">
        <fieldset className="grid gap-2">
          <legend className="mb-1.5 font-medium">Figures from</legend>
          <span role="group" aria-label="Figures from" className="seg justify-self-start">
            <button type="button" aria-pressed={!fixed} onClick={() => setFixed(false)}>Live</button>
            <button type="button" aria-pressed={fixed} onClick={() => setFixed(true)}>Fixed</button>
          </span>
          <p className="text-[12.5px] text-muted-foreground">{fixed ? 'They stay as they are when you save. Changing the dates or limits works them out again.' : 'They are worked out each time someone opens it, and follow the dates.'}</p>
        </fieldset>
        <AboutFields about={about} set={(more: Partial<About>) => setAbout({ ...about, ...more })} offered={offered} kind={kind} queries={usable.some((s) => s.id === 'queries')} left={start.left} />
        <Tick on={about.mark} set={(mark) => setAbout({ ...about, mark })}>Show “Made with OpenOptimize”</Tick>
        {error && <Notice tone="over">{error}</Notice>}
        <button disabled={busy} className={`${primary} justify-self-start max-sm:h-10`}>{busy ? 'Saving…' : was ? 'Save' : 'Build report'}</button>
      </div>
    </form>
  )
}
