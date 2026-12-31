// A link that shows some of a site's figures to anyone who has it, without an account (decision 0232).
import { useId, useState, type FormEvent, type ReactNode } from 'react'
import { ExternalLink, Plus, Share2, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { CopyLink, viewUrl } from '@/components/ShareDialog'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { daysFrom, RANGES } from '@/lib/days'
import { country, DEVICES } from '@/lib/performance'
import { daysName, MEASURES, TYPES, type Measure } from '@/lib/sites'
import type { LinkShows, SiteLink, SiteLinks } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useCan } from '@/lib/session'
import { Pick, primary } from './bits'
import type { Filter } from './filters'

/** What the screen someone shares from is set to. */
export type Start = Partial<Omit<LinkShows, 'screens' | 'measures'>>

/** The filters a link can keep to: by query or URL. */
export const onlyOf = (filters: Filter[]): LinkShows['only'] =>
  filters.flatMap(({ on, operator, value }) => ((on === 'query' || on === 'address') && (operator === 'contains' || operator === 'not_contains') ? [{ on: on === 'query' ? 'query' as const : 'page' as const, operator, value: value.trim() }] : []))

const ALL: Measure[] = ['clicks', 'impressions', 'ctr', 'position']
const COMPARE: [string, string][] = [['previous', 'Previous period'], ['last_year', 'Last year'], ['none', 'No comparison']]
/** The end of that day here, as the link should still open on it. */
const endOf = (day: string) => (day ? new Date(`${day}T23:59:59`).toISOString() : null)
const dayOf = (iso: string | null) => {
  if (!iso) return ''
  const at = new Date(iso)
  return [at.getFullYear(), String(at.getMonth() + 1).padStart(2, '0'), String(at.getDate()).padStart(2, '0')].join('-')
}

export function ShareSite({ site, start }: { site: { id: string; name: string }; start: Start }) {
  const [open, setOpen] = useState(false)
  if (!useCan()('manage')) return null
  return (
    <>
      <button type="button" className="btn max-sm:h-10" onClick={() => setOpen(true)}><Share2 aria-hidden className="size-3.5" />Share</button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <LinkDialog site={site} start={start} />}
      </Dialog>
    </>
  )
}

/** Makes a link, or changes one. Its own dialog, so a list of links can open it too. */
export function LinkDialog({ site, start = {}, link, saved }: { site: { id: string; name: string }; start?: Start; link?: SiteLink; saved?: () => void }) {
  const { data, error } = useLoad(() => api.get<SiteLinks>(`/sites/${site.id}/links`), [site.id])
  const [made, setMade] = useState<SiteLink | null>(null)
  return (
    <DialogContent className="max-h-[min(100dvh-24px,860px)] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[520px]">
      <DialogHeader className="gap-1 pr-8">
        <DialogTitle className="text-[16px] font-semibold">{link ? 'Change this link' : `Share ${site.name}`}</DialogTitle>
        <DialogDescription className="text-[13.5px]">{link ? 'Its address stays the same.' : 'Anyone with the link can see what you choose here, and nothing else. No account needed.'}</DialogDescription>
      </DialogHeader>
      {made ? <Made link={made} another={() => setMade(null)} />
        : !data ? <p className="text-muted-foreground">{error ? error.message : 'Loading…'}</p>
        : <Form site={site} offered={data} start={start} link={link} done={(l) => { if (link) saved?.(); else { setMade(l); saved?.() } }} />}
    </DialogContent>
  )
}

function Made({ link, another }: { link: SiteLink; another: () => void }) {
  return (
    <div className="grid gap-3">
      <Notice>The link is ready.{link.has_password && ' Send its password separately.'}</Notice>
      {link.token && <Input readOnly aria-label="Link" value={viewUrl(link.token)} onFocus={(e) => e.target.select()} className="h-9" />}
      <div className="flex flex-wrap gap-2">
        <CopyLink token={link.token} url={viewUrl} className={primary} />
        {link.token && <a className="btn max-sm:h-10" href={viewUrl(link.token)} target="_blank" rel="noreferrer"><ExternalLink aria-hidden className="size-3.5" />Open</a>}
        <button type="button" className="btn ml-auto max-sm:h-10" onClick={another}>Make another</button>
      </div>
    </div>
  )
}

function Form({ site, offered, start, link, done }: { site: { id: string }; offered: SiteLinks; start: Start; link?: SiteLink; done: (link: SiteLink) => void }) {
  const was = link?.shows
  const [name, setName] = useState(link?.name ?? '')
  const [type, setType] = useState(was?.type ?? offered.types.find((t) => t.id === start.type)?.id ?? 'web')
  // A kind of search the site has no figures for now can still be on a link made when it had.
  const kind = offered.types.find((t) => t.id === type) ?? offered.types[0]!
  const [screens, setScreens] = useState<string[]>(was?.screens ?? ['chart', 'queries', 'pages'])
  const [measures, setMeasures] = useState<Measure[]>(was?.measures ?? ALL)
  const [range, setRange] = useState(was?.range ?? start.range ?? '28')
  const [compare, setCompare] = useState(was?.compare ?? start.compare ?? 'previous')
  const [place, setPlace] = useState(was?.country ?? start.country ?? '')
  const [device, setDevice] = useState<LinkShows['device']>(was?.device ?? start.device ?? '')
  const [only, setOnly] = useState<LinkShows['only']>(was?.only ?? start.only ?? [])
  const [free, setFree] = useState(was?.choose_dates ?? false)
  const [mark, setMark] = useState(was?.mark ?? true)
  const [locked, setLocked] = useState(link?.has_password ?? false)
  const [password, setPassword] = useState('')
  const [ends, setEnds] = useState(dayOf(link?.ends ?? null))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const can = kind.screens.filter((s) => screens.includes(s.id))
  const figures = ALL.filter((m) => measures.includes(m) && (m !== 'position' || kind.position))
  const queries = kind.screens.some((s) => s.id === 'queries')
  const keeps = only.filter((o) => queries || o.on === 'page')
  const flip = <T,>(list: T[], one: T) => (list.includes(one) ? list.filter((x) => x !== one) : [...list, one])
  const dated = (said: string) => { const days = daysFrom(said); return days ? daysName(days.start, days.end) : said }
  const missing = can.length === 0 ? 'Choose at least one thing to show.' : figures.length === 0 ? 'Choose at least one figure.' : keeps.some((o) => !o.value.trim()) ? 'Fill in the filter, or take it out.' : locked && !password && !link?.has_password ? 'Set a password, or turn it off.' : ''

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (missing) return setError(missing)
    setBusy(true)
    setError('')
    const shows: LinkShows = { screens: can.map((s) => s.id), measures: figures, type: kind.id, range, compare, country: place, device: kind.devices ? device : '', only: keeps, choose_dates: free, mark }
    // Left out, a password stays as it is.
    const body = { name, shows, ends: ends === dayOf(link?.ends ?? null) ? link?.ends ?? null : endOf(ends), ...(!locked ? { password: '' } : password ? { password } : {}) }
    try {
      done(link ? await api.put<SiteLink>(`/site-links/${link.id}`, body) : await api.post<SiteLink>(`/sites/${site.id}/links`, body))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} className="grid gap-4">
      <label className="grid gap-1.5">
        <span className="font-medium">Who is it for?</span>
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Only you and your team see this" className="h-9 max-sm:h-10" />
      </label>
      <Part name="Show">
        {kind.screens.map((s) => <Tick key={s.id} on={screens.includes(s.id)} set={() => setScreens(flip(screens, s.id))}>{s.name}</Tick>)}
      </Part>
      <Part name="Figures">
        {ALL.filter((m) => m !== 'position' || kind.position).map((m) => <Tick key={m} on={measures.includes(m)} set={() => setMeasures(flip(measures, m))}>{MEASURES[m]}</Tick>)}
      </Part>
      <fieldset className="grid gap-1.5">
        <legend className="mb-1.5 font-medium">Dates</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          <Pick label="Dates" value={range} set={setRange} options={[...(RANGES[range] ? [] : [[range, dated(range)] as [string, string]]), ...Object.entries(RANGES)]} />
          <Pick label="Compared with" value={compare} set={setCompare} options={[...(COMPARE.some(([c]) => c === compare) ? [] : [[compare, dated(compare)] as [string, string]]), ...COMPARE]} />
        </div>
        <Tick on={free} set={setFree}>They can choose other dates</Tick>
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 font-medium">Limit to</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          <Pick label="Search type" value={kind.id} set={(t) => setType(t as LinkShows['type'])} options={offered.types.map((t): [string, string] => [t.id, TYPES[t.id].name])} />
          <Pick label="Country" value={place} set={setPlace} options={[['', 'All countries'], ...(!place || offered.countries.some(([c]) => c === place) ? [] : [[place, 'Unknown'] as [string, string]]), ...offered.countries.map(([code, short]): [string, string] => [code, country(short)])]} />
          {kind.devices && <Pick label="Device" value={device} set={(d) => setDevice(d as LinkShows['device'])} options={[['', 'All devices'], ...DEVICES]} />}
        </div>
        {keeps.map((o, n) => {
          const put = (next: Partial<typeof o>) => setOnly(keeps.map((x, i) => (i === n ? { ...x, ...next } : x)))
          return (
            <div key={n} className="flex flex-wrap items-center gap-2">
              <Pick label={`Filter ${n + 1}: on`} value={o.on} set={(on) => put({ on: on as typeof o.on })} options={[...(queries ? [['query', 'Query'] as [string, string]] : []), ['page', 'URL']]} />
              <Pick label={`Filter ${n + 1}: how`} value={o.operator} set={(operator) => put({ operator: operator as typeof o.operator })} options={[['contains', 'contains'], ['not_contains', 'doesn’t contain']]} />
              <Input aria-label={`Filter ${n + 1}: text`} value={o.value} maxLength={200} onChange={(e) => put({ value: e.target.value })} className="h-8 min-w-[110px] flex-1 max-sm:h-10" />
              <button type="button" aria-label={`Remove filter ${n + 1}`} className="tool tool-touch flex-none" onClick={() => setOnly(keeps.filter((_, i) => i !== n))}><X aria-hidden className="size-4" /></button>
            </div>
          )
        })}
        {keeps.length < 10 && <button type="button" className="btn justify-self-start max-sm:h-10" onClick={() => setOnly([...keeps, { on: 'page', operator: 'contains', value: '' }])}><Plus aria-hidden className="size-3.5" />Add a filter</button>}
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-1.5 font-medium">Access</legend>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Tick on={locked} set={setLocked}>Needs a password</Tick>
          {locked && <Input type="password" autoComplete="new-password" aria-label="Password" value={password} maxLength={128} onChange={(e) => setPassword(e.target.value)} placeholder={link?.has_password ? 'Unchanged' : 'At least 8 characters'} className="h-8 min-w-[160px] flex-1 max-sm:h-10" />}
        </div>
        <label className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span>Ends after</span>
          <Input type="date" value={ends} min={dayOf(new Date().toISOString())} onChange={(e) => setEnds(e.target.value)} className="h-8 w-[160px] max-sm:h-10" />
          {!ends && <span className="text-muted-foreground">No end date</span>}
        </label>
        <Tick on={mark} set={setMark}>Show “Made with OpenOptimize”</Tick>
      </fieldset>
      {error && <Notice tone="over">{error}</Notice>}
      <button disabled={busy} className={`${primary} justify-self-start`}>{link ? 'Save' : 'Create link'}</button>
    </form>
  )
}

function Part({ name, children }: { name: string; children: ReactNode }) {
  return <fieldset><legend className="mb-1.5 font-medium">{name}</legend><div className="flex flex-wrap gap-x-4 gap-y-2">{children}</div></fieldset>
}

function Tick({ on, set, children }: { on: boolean; set: (on: boolean) => void; children: ReactNode }) {
  const id = useId()
  return (
    <span className="flex items-center gap-2 max-sm:min-h-8">
      <input id={id} type="checkbox" className="size-4 flex-none accent-(--brand)" checked={on} onChange={(e) => set(e.target.checked)} />
      <label htmlFor={id}>{children}</label>
    </span>
  )
}
