// A link that shows some of a site's figures, or a report on it, to anyone who has it, without an
// account (decisions 0232 and 0233).
import { useState, type FormEvent, type ReactNode } from 'react'
import { ExternalLink, FilePlus2, Files, Link2, Share2 } from 'lucide-react'
import { Link } from 'react-router'
import { Notice } from '@/components/Head'
import { CopyLink, viewUrl } from '@/components/ShareDialog'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api, ApiError } from '@/lib/api'
import { describe, isGroup, type Choice, type Group, type Item } from '@/lib/filters'
import type { About, LinkShows, SiteLink, SiteLinks } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useCan } from '@/lib/session'
import { AboutFields, flip, kindOf, lacks, Part, startOf, Tick, tidy } from './AboutFields'
import { primary } from './bits'
import { addresses, EmailFields, emailed, emailOf } from './EmailFields'

/** What the screen someone shares from is set to. `left` is any of its filters that can't come along, in words. */
export type Start = Partial<Omit<About, 'measures'>> & { left?: string }

const ONLY_MOST = 10
/** The filters a link or report can keep to, which is by plain words in a query or URL, all of which have to hold. The rest are said, never
 * dropped in silence: they could be there to keep something out of sight. `more` is what else narrows the list, in words. */
export function carried(group: Group, countries: Choice[] = [], more: string[] = []): Pick<Start, 'only' | 'left'> {
  const only: LinkShows['only'] = []
  const left: Item[] = []
  for (const item of group.items) {
    const plain = !isGroup(item) && (item.on === 'query' || item.on === 'address') && (item.operator === 'contains' || item.operator === 'not_contains') && item.value.trim().length <= 200
    if (plain && only.length < ONLY_MOST) only.push({ on: item.on === 'query' ? 'query' : 'page', operator: item.operator as 'contains' | 'not_contains', value: item.value.trim() })
    else left.push(item)
  }
  const any = group.join === 'any' && group.items.length > 1
  const said = any ? describe(group, countries) : left.length ? describe({ join: 'all', items: left }, countries) : ''
  return { only: any ? [] : only, left: [said, ...more].filter(Boolean).join('; ') || undefined }
}

/** The end of that day here, as the link should still open on it. */
const endOf = (day: string) => (day ? new Date(`${day}T23:59:59`).toISOString() : null)
const dayOf = (iso: string | null) => {
  if (!iso) return ''
  const at = new Date(iso)
  return [at.getFullYear(), String(at.getMonth() + 1).padStart(2, '0'), String(at.getDate()).padStart(2, '0')].join('-')
}

export function ShareSite({ site, start }: { site: { id: string; name: string }; start: Start }) {
  const [menu, setMenu] = useState(false)
  const [open, setOpen] = useState(false)
  if (!useCan()('manage')) return null
  const item = 'nav-item max-sm:h-10'
  return (
    <>
      <Popover open={menu} onOpenChange={setMenu}>
        <PopoverTrigger render={<button type="button" className="btn max-sm:h-10" />}><Share2 aria-hidden className="size-3.5" />Share</PopoverTrigger>
        <PopoverContent align="end" className="w-48 gap-0 p-1 text-[13.5px]">
          <button type="button" className={item} onClick={() => { setMenu(false); setOpen(true) }}><Link2 aria-hidden className="size-4" />Send a link</button>
          <Link className={item} to={`/sites/${site.id}/site-reports/new`} state={start}><FilePlus2 aria-hidden className="size-4" />Build a report</Link>
          <Link className={item} to={`/sites/${site.id}/site-reports`}><Files aria-hidden className="size-4" />Built reports</Link>
        </PopoverContent>
      </Popover>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <LinkDialog site={site} start={start} />}
      </Dialog>
    </>
  )
}

type DialogProps = { site: { id: string; name: string }; start?: Start; link?: SiteLink; report?: { id: string; title: string; fixed?: boolean }; saved?: () => void }

/** Makes a link, or changes one. Its own dialog, so a list of links can open it too. */
export function LinkDialog({ site, start = {}, link, report, saved }: DialogProps) {
  const about = report ?? (link?.report_id ? { id: link.report_id, title: link.report } : undefined)
  const [made, setMade] = useState<SiteLink | null>(null)
  const done = (l: SiteLink) => {
    if (!link) setMade(l)
    saved?.()
  }
  return (
    <DialogContent className="max-h-[min(100dvh-24px,860px)] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[520px]">
      <DialogHeader className="gap-1 pr-8">
        <DialogTitle className="text-[16px] font-semibold">{link ? 'Change this link' : `Share ${about ? `“${about.title}”` : site.name}`}</DialogTitle>
        <DialogDescription className="text-[13.5px]">{link ? 'Its address stays the same.' : about ? 'Anyone with the link can see this report, and nothing else. No account needed.' : 'Anyone with the link can see what you choose here, and nothing else. No account needed.'}</DialogDescription>
      </DialogHeader>
      {made ? <Made link={made} another={() => setMade(null)} />
        : about ? <ReportLink site={site} link={link} done={done} report={about} />
        : <Figures site={site} start={start} link={link} done={done} />}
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

type Saves = { site: { id: string }; link?: SiteLink; done: (link: SiteLink) => void }

/** A report has its own choices: what is left is who gets it. */
function ReportLink({ report, ...saves }: Saves & { report: { id: string; fixed?: boolean } }) {
  const { data } = useLoad(() => api.get<{ why_not: string }>('/site-links/email'), [])
  const was = saves.link?.email
  const [email, setEmail] = useState(() => emailOf(was))
  // Fixed figures say the same each time, so there is nothing to send again.
  const offered = data && (!report.fixed || was)
  // Left out unless it was changed, so renaming a link never touches who gets it.
  const changed = JSON.stringify(emailed(email)) !== JSON.stringify(emailed(emailOf(was)))
  const missing = email.on && addresses(email.to).length === 0 ? 'Add an email address, or turn the schedule off.' : ''
  return (
    <LinkForm {...saves} missing={missing} body={() => ({ report_id: report.id, ...(offered && changed ? { email: emailed(email) } : {}) })}
      extra={offered && <EmailFields value={email} set={setEmail} why={data.why_not} was={was} />} />
  )
}

/** What a link shows, for one to figures. */
function Figures(props: Saves & { start: Start }) {
  const { data, error } = useLoad(() => api.get<SiteLinks>(`/sites/${props.site.id}/links`), [props.site.id])
  return data ? <Chosen {...props} offered={data} /> : <p className="text-muted-foreground">{error ? error.message : 'Loading…'}</p>
}

function Chosen({ offered, start, link, ...saves }: Saves & { start: Start; offered: SiteLinks }) {
  const was = link?.shows
  const [about, setAbout] = useState(() => startOf(offered, start, was))
  const [screens, setScreens] = useState<string[]>(was?.screens ?? ['chart', 'queries', 'pages'])
  const [free, setFree] = useState(was?.choose_dates ?? false)
  const kind = kindOf(offered, about) as SiteLinks['types'][number]
  const can = kind.screens.filter((s) => screens.includes(s.id))
  const queries = kind.screens.some((s) => s.id === 'queries')
  const set = (next: Partial<About>) => setAbout({ ...about, ...next })
  const shows = { ...tidy(about, kind, queries), screens: can.map((s) => s.id), choose_dates: free }
  return (
    <LinkForm {...saves} link={link} body={() => ({ shows })} missing={can.length === 0 ? 'Choose at least one thing to show.' : lacks(shows)}
      extra={<Tick on={about.mark} set={(mark) => set({ mark })}>Show “Made with OpenOptimize”</Tick>}>
      <Part name="Show">
        {kind.screens.map((s) => <Tick key={s.id} on={screens.includes(s.id)} set={() => setScreens(flip(screens, s.id))}>{s.name}</Tick>)}
      </Part>
      <AboutFields about={about} set={set} offered={offered} kind={kind} queries={queries} left={was ? '' : start.left}>
        <Tick on={free} set={setFree}>They can choose other dates</Tick>
      </AboutFields>
    </LinkForm>
  )
}

/** Who a link is for and who can open it, which every link has. */
function LinkForm({ site, link, done, body, missing = '', extra, children }: Saves & { body: () => object; missing?: string; extra?: ReactNode; children?: ReactNode }) {
  const [name, setName] = useState(link?.name ?? '')
  const [locked, setLocked] = useState(link?.has_password ?? false)
  const [password, setPassword] = useState('')
  const [ends, setEnds] = useState(dayOf(link?.ends ?? null))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lacking = missing || (locked && !password && !link?.has_password ? 'Set a password, or turn it off.' : '')

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (lacking) return setError(lacking)
    setBusy(true)
    setError('')
    // Left out, a password stays as it is.
    const sent = { name, ...body(), ends: ends === dayOf(link?.ends ?? null) ? link?.ends ?? null : endOf(ends), ...(!locked ? (link?.has_password ? { password: '' } : {}) : password ? { password } : {}) }
    try {
      done(link ? await api.put<SiteLink>(`/site-links/${link.id}`, sent) : await api.post<SiteLink>(`/sites/${site.id}/links`, sent))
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
      {children}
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
        {extra}
      </fieldset>
      {error && <Notice tone="over">{error}</Notice>}
      <button disabled={busy} className={`${primary} justify-self-start`}>{link ? 'Save' : 'Create link'}</button>
    </form>
  )
}
