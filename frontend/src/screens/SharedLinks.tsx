import { useState } from 'react'
import { Link } from 'react-router'
import { Head, Notice } from '@/components/Head'
import { CopyLink } from '@/components/ShareDialog'
import { api } from '@/lib/api'
import { ago } from '@/lib/format'
import type { ShareLink } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const tabs = ['All', 'Active', 'Ended'] as const

export function SharedLinks() {
  const [tab, setTab] = useState<(typeof tabs)[number]>('All')
  const { data, error, loading, reload } = useLoad(() => api.get<ShareLink[]>('/links'), [])
  const links = data ?? []
  const rows = links.filter((l) => tab === 'All' || (tab === 'Ended') === Boolean(l.revoked))
  const end = async (id: string) => { await api.delete(`/links/${id}`); await reload() }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Shared links" sub="A link opens one brief and its draft in the browser. The person needs no account and sees nothing else in your workspace.">
        <div className="seg">{tabs.map((t) => <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}</button>)}</div>
      </Head>
      {error && <div className="mx-6 mb-3 max-sm:mx-4"><Notice tone="over">{error.message}</Notice></div>}
      {/* Keep column widths readable and scroll sideways on narrow windows, matching the briefs list. */}
      <div tabIndex={0} role="region" aria-label="Shared links" className="min-h-0 flex-1 overflow-auto px-3 pb-4 outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
        <div className="min-w-[1052px]">
          <div className="flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground">
            <span className="min-w-[200px] flex-1">Brief</span><span className="w-[150px] flex-none">Shared with</span><span className="w-[130px] flex-none">Access</span><span className="w-[120px] flex-none">Last opened</span><span className="w-[110px] flex-none">Created</span><span className="w-[92px] flex-none">State</span><span className="w-[170px] flex-none" />
          </div>
          {rows.map((l) => {
            const ended = Boolean(l.revoked)
            return (
              <div key={l.id} className="flex h-12 items-center gap-4 rounded-[10px] px-3 hover:bg-muted">
                <Link to={`/briefs/${l.brief_id}`} className={`min-w-[200px] flex-1 truncate font-medium hover:underline ${ended ? 'text-muted-foreground' : ''}`}>{l.keyword}</Link>
                <span className="flex w-[150px] flex-none items-center gap-2"><span className="grid size-5 flex-none place-items-center rounded-full bg-accent text-[9.5px] font-semibold">{(l.label || '?')[0]!.toUpperCase()}</span><span className="truncate">{l.label || 'Unnamed link'}</span></span>
                <span className="w-[130px] flex-none text-muted-foreground" title={l.can_edit_brief ? 'Can write the draft and change the instructions' : undefined}>{l.can_edit ? (l.can_edit_brief ? 'Write + instructions' : 'Can write') : 'View only'}</span>
                <span className="w-[120px] flex-none text-muted-foreground">{l.last_used ? ago(l.last_used) : 'Not yet'}</span>
                <span className="w-[110px] flex-none text-muted-foreground">{ago(l.created)}</span>
                <span className="w-[92px] flex-none"><span className="tag" data-status={ended ? 'missing' : 'ok'}>{ended ? 'Ended' : 'Active'}</span></span>
                <span className="flex w-[170px] flex-none items-center justify-end gap-1.5">
                  {!ended && <><CopyLink token={l.token} /><button className="btn" onClick={() => void end(l.id)}>End</button></>}
                </span>
              </div>
            )
          })}
        </div>
        {!loading && !error && rows.length === 0 && (
          <p className="px-6 py-16 text-center text-muted-foreground">{links.length === 0 ? 'No links yet. Open a brief and choose Share to send it to a writer.' : 'No links here.'}</p>
        )}
      </div>
    </div>
  )
}
