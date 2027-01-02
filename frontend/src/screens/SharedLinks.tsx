import { useState } from 'react'
import { Mail } from 'lucide-react'
import { Link } from 'react-router'
import { Head, Notice } from '@/components/Head'
import { CopyLink, linkUrl, viewUrl } from '@/components/ShareDialog'
import { LinkDialog } from '@/components/site/ShareSite'
import { Dialog } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { ago, shortDate } from '@/lib/format'
import { useCan } from '@/lib/session'
import { dayName, plural } from '@/lib/sites'
import type { ShareLink, LinkEmail, SiteLink } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const tabs = ['All', 'Active', 'Ended'] as const
/** Either kind of link, as a row of one list. */
type Row = { id: string; what: string; to: string; kind: string; label: string; access: string; hint?: string; by: string; used: string | null; created: string; ended: boolean; ends: string | null; token: string | null; site?: SiteLink }

const ofBrief = (l: ShareLink): Row => ({
  id: l.id, what: l.keyword, to: `/briefs/${l.brief_id}`, kind: 'Brief', label: l.label, by: l.made_by, used: l.last_used, created: l.created, ended: Boolean(l.revoked), ends: null, token: l.token,
  access: l.can_edit ? (l.can_edit_brief ? 'Can write and edit instructions' : 'Can write') : 'View only', hint: l.can_edit_brief ? 'Can write the draft and change the instructions' : undefined,
})
const ofSite = (l: SiteLink): Row => ({
  id: l.id, what: l.report_id ? `${l.report}, ${l.site}` : l.site, to: l.report_id ? `/sites/${l.site_id}/site-reports/${l.report_id}` : `/sites/${l.site_id}/overview`, kind: l.report_id ? 'Report' : 'Site', label: l.name, by: l.made_by, used: l.last_used, created: l.created, token: l.token, site: l,
  ended: Boolean(l.revoked) || (l.ends !== null && new Date(l.ends) <= new Date()), ends: l.ends, access: l.has_password ? 'View, password' : 'View only',
})

const mailed = ({ to, every, next_on, trouble }: LinkEmail) => trouble || `Emailed every ${every} to ${plural(to.length, 'person', 'people')}. Next on ${dayName(next_on, true)}.`

/** What a column is, where there is no heading above it. */
const Name = ({ children }: { children: string }) => <span className="@min-[1130px]:hidden">{children} </span>

export function SharedLinks() {
  const [tab, setTab] = useState<(typeof tabs)[number]>('All')
  const manages = useCan()('manage')
  const [changing, setChanging] = useState<SiteLink | null>(null)
  const [failed, setFailed] = useState('')
  const { data, error, loading, reload } = useLoad(async () => {
    const [briefs, sites] = await Promise.all([api.get<ShareLink[]>('/links'), manages ? api.get<SiteLink[]>('/site-links') : []])
    return [...briefs.map(ofBrief), ...sites.map(ofSite)].sort((a, b) => b.created.localeCompare(a.created))
  }, [manages])
  const links = data ?? []
  const rows = links.filter((l) => tab === 'All' || (tab === 'Ended') === l.ended)
  const end = async (l: Row) => {
    setFailed('')
    try {
      await api.delete(l.site ? `/site-links/${l.id}` : `/links/${l.id}`)
    } catch (e) {
      setFailed(e instanceof ApiError ? e.message : 'Couldn’t end the link. Try again.')
    }
    await reload()
  }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Shared links" sub="Links you’ve shared to briefs, sites and reports. No account is needed to open one.">
        <div className="seg">{tabs.map((t) => <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}</button>)}</div>
      </Head>
      {(error || failed) && <div className="mx-6 mb-3 max-sm:mx-4"><Notice tone="over">{error?.message ?? failed}</Notice></div>}
      {/* One line each where there is room, and a few lines each where there isn't. */}
      <div tabIndex={0} role="region" aria-label="Shared links" className="@container min-h-0 flex-1 overflow-y-auto px-3 pb-4 outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring max-sm:px-1">
        <div className="hidden h-9 items-center gap-3 px-3 text-[12.5px] text-muted-foreground @min-[1130px]:flex">
          <span className="min-w-[160px] flex-1">Shared</span><span className="w-[48px] flex-none">Kind</span><span className="w-[128px] flex-none">Shared with</span><span className="w-[130px] flex-none">Access</span><span className="w-[82px] flex-none">Made by</span><span className="w-[88px] flex-none">Last opened</span><span className="w-[84px] flex-none">Created</span><span className="w-[58px] flex-none">State</span><span className="w-[232px] flex-none" />
        </div>
        {rows.map((l) => (
          <div key={l.id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-[10px] px-3 py-3 hover:bg-muted @min-[1130px]:h-12 @min-[1130px]:flex-nowrap @min-[1130px]:py-0">
            <Link to={l.to} title={l.what} className={`min-w-0 flex-1 basis-full truncate font-medium hover:underline @min-[1130px]:min-w-[160px] @min-[1130px]:basis-0 ${l.ended ? 'text-muted-foreground' : ''}`}>{l.what}</Link>
            <span className="flex-none text-muted-foreground @min-[1130px]:w-[48px]">{l.kind}</span>
            <span className="flex min-w-0 items-center gap-2 @min-[1130px]:w-[128px] @min-[1130px]:flex-none"><span className="grid size-5 flex-none place-items-center rounded-full bg-accent text-[9.5px] font-semibold">{(l.label || '?')[0]!.toUpperCase()}</span><span className="truncate">{l.label || 'Unnamed link'}</span></span>
            <span className="flex-none truncate text-muted-foreground @min-[1130px]:w-[130px]" title={l.hint}>{l.access}{!l.ended && l.site?.email && l.site.email.to.length > 0 && <Mail role="img" aria-label={mailed(l.site.email)} className={`ml-1.5 inline size-3.5 ${l.site.email.trouble ? 'text-(--over)' : 'text-muted-foreground'}`}><title>{mailed(l.site.email)}</title></Mail>}</span>
            <span className="min-w-0 truncate text-muted-foreground @min-[1130px]:w-[82px] @min-[1130px]:flex-none" title={l.by}><Name>Made by</Name>{l.by || 'Someone who left'}</span>
            <span className="flex-none text-muted-foreground @min-[1130px]:w-[88px]"><Name>Last opened:</Name>{l.used ? ago(l.used) : 'Not yet'}</span>
            <span className="flex-none text-muted-foreground @min-[1130px]:w-[84px]"><Name>Created</Name>{ago(l.created)}</span>
            <span className="flex-none @min-[1130px]:w-[58px]"><span className="tag" data-status={l.ended ? 'missing' : 'ok'} title={l.ends ? `${l.ended ? 'Ended' : 'Ends'} ${shortDate(l.ends)}` : undefined}>{l.ended ? 'Ended' : 'Active'}</span></span>
            <span className="flex basis-full items-center gap-1.5 max-sm:*:h-10 @min-[1130px]:w-[232px] @min-[1130px]:flex-none @min-[1130px]:basis-auto @min-[1130px]:justify-end">
              {l.site && (l.site.shows || l.site.report_id) && !l.site.revoked && <button className="btn" onClick={() => setChanging(l.site!)}>Change</button>}
              {!l.ended && <><CopyLink token={l.token} url={l.site ? viewUrl : linkUrl} /><button className="btn" onClick={() => void end(l)}>End link</button></>}
            </span>
          </div>
        ))}
        {!loading && !error && rows.length === 0 && (
          <p className="px-6 py-16 text-center text-muted-foreground">{links.length === 0 ? 'No links yet. Choose Share in a brief, or on a site’s Overview.' : 'No links here.'}</p>
        )}
      </div>
      <Dialog open={changing !== null} onOpenChange={(open) => { if (!open) setChanging(null) }}>
        {changing && <LinkDialog key={changing.id} site={{ id: changing.site_id, name: changing.site }} link={changing} saved={() => { setChanging(null); void reload() }} />}
      </Dialog>
    </div>
  )
}
