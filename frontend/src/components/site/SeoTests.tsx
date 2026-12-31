// What a change to some pages did to their clicks, set against similar pages (decision 0173).
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router'
import { ChevronDown, Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { googleToday } from '@/lib/marks'
import { LENGTH, LENGTHS, moved, range, standing, verdict } from '@/lib/seo-tests'
import { useCan } from '@/lib/session'
import { count, daysName, plural } from '@/lib/sites'
import type { SeoTest, SeoTestList, SeoTestPages, SeoTestResult, Site } from '@/lib/types'
import { percent } from '@/lib/updates'
import { useLoad } from '@/lib/useLoad'
import { Blank, Figure, Foot, primary } from './bits'
import { PageLink, pageName } from './Marks'
import { field, PagePicker, type Known } from './NoteDialog'

const ROWS = 5

type Props = { site: Site; open: string; page: number; change: (next: Record<string, string | undefined>) => void; reload: () => void }

export function SeoTests({ site, open, page, change, reload }: Props) {
  const can = useCan()
  const [adding, setAdding] = useState(false)
  // A link to a test opens the page it is on.
  const [at, setAt] = useState(page === 1 ? open : '')
  const { data, error, fresh, reload: again } = useLoad(() => api.get<SeoTestList>(`/sites/${site.id}/seo-tests?${new URLSearchParams({ page: String(page), ...(at && page === 1 && { at }) })}`), [site.id, page, at])
  const changed = () => { void again(); reload() }
  const add = can('change') && <button type="button" className={primary} onClick={() => setAdding(true)}><Plus aria-hidden className="size-4" />Start test</button>
  if (!data) {
    return error
      ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void again()}>Try again</button></Blank>
      : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
  }
  return (
    <>
      {data.total === 0 ? (
        <Blank title="No tests yet">
          <p className="max-w-[48ch] text-muted-foreground">Say which pages you changed and when. Their clicks before and after are compared with those of similar pages that didn’t change.</p>
          {add}
        </Blank>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4">
            <div className="flex items-center justify-between gap-3 pb-2">
              <p className="text-muted-foreground">{plural(data.total, 'test')}</p>
              {add}
            </div>
            <ul className={`divide-y border-t ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
              {data.rows.map((test) => <Row key={test.id} site={site} test={test} open={open === test.id} flip={() => change({ open: open === test.id ? '' : test.id })} gone={changed} />)}
            </ul>
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(n) => { setAt(''); change({ page: n > 1 ? String(n) : '', open: '' }) }} />
        </>
      )}
      {adding && <TestDialog site={site} close={() => setAdding(false)} saved={(test) => { setAt(test.id); changed(); change({ page: '', open: test.id }) }} />}
    </>
  )
}

function Row({ site, test, open, flip, gone }: { site: Site; test: SeoTest; open: boolean; flip: () => void; gone: () => void }) {
  return (
    <li>
      <button type="button" aria-expanded={open} className="relative -mx-2 flex w-[calc(100%+1rem)] gap-x-4 gap-y-1 rounded-md px-2 py-3 text-left hover:bg-accent max-sm:flex-wrap max-sm:pr-8" onClick={flip}>
        <span className="w-28 flex-none tabular-nums text-muted-foreground max-sm:basis-full">{daysName(test.changed, test.changed)}</span>
        <span className="min-w-0 flex-1">
          <span className="block font-medium wrap-anywhere">{test.name}</span>
          <span className="block truncate text-muted-foreground">{test.pages.length === 1 ? pageName(test.pages[0]!, site) : plural(test.pages.length, 'page')}</span>
        </span>
        <span className="flex-none text-muted-foreground max-sm:basis-full">{standing(test)}</span>
        <ChevronDown aria-hidden className={`mt-0.5 size-4 flex-none text-muted-foreground max-sm:absolute max-sm:right-2 max-sm:top-3 ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && <Detail site={site} test={test} gone={gone} />}
    </li>
  )
}

function Detail({ site, test, gone }: { site: Site; test: SeoTest; gone: () => void }) {
  const can = useCan()
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  const [wrong, setWrong] = useState('')
  const remove = async () => {
    if (!sure) return setSure(true)
    setBusy(true)
    try {
      await api.delete(`/sites/${site.id}/seo-tests/${test.id}`)
      gone()
    } catch (e) {
      setWrong(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  const scored = test.score !== null || test.score_before !== null
  const sent = (
    <>
      {scored && <><dt>Content score</dt><dd className="tabular-nums">{test.score_before === null ? 'Not known' : Math.round(test.score_before)} before, {test.score === null ? 'not known' : Math.round(test.score)} after</dd></>}
      {test.brief && <><dt>Sent</dt><dd><Link to={`/briefs/${test.brief}`} className="font-medium hover:underline">Open the brief</Link>{test.revision !== null && <span className="text-muted-foreground"> · edit {count(test.revision)}</span>}</dd></>}
    </>
  )
  return (
    <div className="space-y-5 pb-6 pt-1">
      {can('manage') ? <Result site={site} test={test} sent={sent} /> : <><p className="text-muted-foreground">Owners and admins see what it did, as it comes from Search Console.</p><dl className={facts}>{sent}</dl></>}
      {wrong && <Notice tone="over">{wrong}</Notice>}
      {can('change') && <button type="button" className="btn" disabled={busy} onClick={() => void remove()}>{sure ? 'Delete for good' : 'Delete test'}</button>}
    </div>
  )
}

const facts = 'grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 [&>dt]:text-muted-foreground'

function Result({ site, test, sent }: { site: Site; test: SeoTest; sent: ReactNode }) {
  const { data: r, error, reload } = useLoad(() => api.get<SeoTestResult>(`/sites/${site.id}/seo-tests/${test.id}`), [site.id, test.id])
  if (!r) return <p className="text-muted-foreground">{error ? <>{error.message} <button type="button" className="font-medium text-foreground underline underline-offset-2" onClick={() => void reload()}>Try again</button></> : 'Loading…'}</p>
  const said = verdict(r, test)
  const own = moved(r)
  const judged = r.low !== null
  return (
    <>
      <div>
        <p className={`text-[16px] font-semibold ${said.tone === 'good' ? 'text-good' : said.tone === 'over' ? 'text-over' : ''}`}>{said.text}</p>
        {said.why && <p className="text-muted-foreground">{said.why}</p>}
      </div>
      <dl className={facts}>
        <dt>Compared</dt>
        <dd className="tabular-nums">{daysName(r.before.start, r.before.end)} with {daysName(r.after.start, r.after.end)}</dd>
        {r.now && r.was && <>
          <dt>Clicks</dt>
          <dd className="tabular-nums">{count(r.was.clicks)} before, {count(r.now.clicks)} after{own && ` (${own})`}</dd>
          <dt>Position</dt>
          <dd className="tabular-nums">{r.was.position === null ? 'None' : r.was.position.toFixed(1)} before, {r.now.position === null ? 'none' : r.now.position.toFixed(1)} after</dd>
        </>}
        {sent}
        {r.similar_change !== null && <><dt>Similar pages</dt><dd className="tabular-nums">{percent(r.similar_change)} <span className="text-muted-foreground">is the middle one of {count(r.similar.length)}</span></dd></>}
        {judged && <><dt>Likely effect</dt><dd className="tabular-nums">{range(r)} <span className="text-muted-foreground">from how far these pages drifted from similar ones over {plural(r.weeks, 'week')} before</span></dd></>}
        {r.young.length > 0 && <><dt>Left out</dt><dd>{r.young.slice(0, ROWS).map((page) => <span key={page.address} className="block">{pageName(page, site)}</span>)}{r.young.length > ROWS && <span className="block text-muted-foreground">and {count(r.young.length - ROWS)} more</span>}<span className="text-muted-foreground">Too few weeks of figures before the change.</span></dd></>}
        {r.cut_short > 0 && <><dt>Missing rows</dt><dd>Google sent only part of its list on {plural(r.cut_short, 'day')}. Pages with the fewest clicks may be missing.</dd></>}
        {r.updates.length > 0 && <><dt>Google updates</dt><dd>{r.updates.join(', ')}. Similar pages went through {r.updates.length === 1 ? 'it' : 'them'} too, but may have been affected differently.</dd></>}
        {r.changes.length > 0 && <><dt>Also changed</dt><dd>{r.changes.slice(0, ROWS).map((c, i) => <span key={i} className="block">{daysName(c.day, c.day)} · {pageName(c.page, site)}</span>)}{r.changes.length > ROWS && <span className="block text-muted-foreground">and {count(r.changes.length - ROWS)} more</span>}<span className="text-muted-foreground">Its effect can’t be told apart.</span></dd></>}
      </dl>
      {r.pages.length > 0 && (
        <div className="grid gap-5 xl:grid-cols-2">
          <Beside site={site} title="Tested pages" rows={r.pages} />
          {r.similar.length > 0 && <Beside site={site} title="Similar pages" rows={r.similar} note={`Nearest in clicks before the change, and not known to have changed.${r.unread ? ` ${plural(r.unread, 'wasn’t', 'weren’t')} read both before and after, so a change could be missed.` : ''}`} />}
        </div>
      )}
    </>
  )
}

function Beside({ site, title, rows, note }: { site: Site; title: string; rows: SeoTestPages; note?: string }) {
  const [all, setAll] = useState(false)
  return (
    <section aria-label={title} className="min-w-0 self-start rounded-xl border">
      <h3 className="px-4 pb-2 pt-3 font-semibold">{title}</h3>
      <ul className="px-4 pb-3">
        {(all ? rows : rows.slice(0, ROWS)).map(({ page, now, before }) => (
          <li key={page.address} className="flex gap-3 py-1.5">
            <span className="flex min-w-0 flex-1"><PageLink site={site} page={page} /></span>
            <span className="flex flex-none items-baseline gap-2 tabular-nums [&>span]:inline"><Figure now={now} before={before} of="clicks" /></span>
          </li>
        ))}
        {rows.length > ROWS && !all && <li className="pt-1.5"><button type="button" className="font-medium hover:underline" onClick={() => setAll(true)}>Show all {count(rows.length)}</button></li>}
      </ul>
      {note && <p className="border-t px-4 py-2 text-[12.5px] text-muted-foreground">{note}</p>}
    </section>
  )
}

function TestDialog({ site, close, saved }: { site: Site; close: () => void; saved: (test: SeoTest) => void }) {
  const today = googleToday()
  const [name, setName] = useState('')
  const [day, setDay] = useState(today)
  const [weeks, setWeeks] = useState(LENGTH)
  const [pages, setPages] = useState<Known[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const right = name.trim() !== '' && day !== '' && pages.length > 0
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!right || busy) return
    setBusy(true)
    setError('')
    try {
      const test = await api.post<SeoTest>(`/sites/${site.id}/seo-tests`, { name: name.trim(), changed: day, weeks, pages: pages.map((p) => p.id) })
      close()
      saved(test)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(next) => { if (!next && !busy) close() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[480px]">
        <form onSubmit={(e) => void submit(e)} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">Start test</DialogTitle>
            <DialogDescription className="sr-only">Which pages changed, when, and how long to wait</DialogDescription>
          </DialogHeader>
          <label className="space-y-1"><span className="block text-[12.5px] text-muted-foreground">What changed</span>
            <input value={name} maxLength={120} required disabled={busy} placeholder="Shorter titles" className={field} onChange={(e) => setName(e.target.value)} /></label>
          <label className="space-y-1"><span className="block text-[12.5px] text-muted-foreground">Day it changed</span>
            <input type="date" value={day} required disabled={busy} className={field} onChange={(e) => setDay(e.target.value)} /></label>
          <div className="space-y-1">
            <span className="block text-[12.5px] text-muted-foreground">Weeks to compare, before and after</span>
            <span role="group" aria-label="Weeks to compare" className="seg">
              {LENGTHS.map((n) => <button key={n} type="button" aria-pressed={weeks === n} className="max-sm:h-9!" onClick={() => setWeeks(n)}>{n}</button>)}
            </span>
            <span className="block text-[12.5px] text-muted-foreground">Needs {Math.max(3 * weeks, 6)} weeks of figures before that day. It can’t be changed later, as stopping when it looks good finds effects that aren’t there.</span>
          </div>
          <PagePicker site={site} chosen={pages} set={setPages} />
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={!right || busy}>Start test</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
