import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Ring } from '@/components/Ring'
import { api } from '@/lib/api'
import { ago } from '@/lib/format'
import { stageOf, stageTag, type Stage } from '@/lib/status'
import type { BriefRow } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const tabs = ['All', 'With writer', 'Draft', 'At target'] as const
type Tab = (typeof tabs)[number]

const inTab = (tab: Tab, stage: Stage) => tab === 'All' || stage === tab || (tab === 'Draft' && (stage === 'Building' || stage === 'Choose pages' || stage === 'Failed'))

export function Briefs() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const query = (params.get('q') ?? '').trim().toLowerCase()
  const [tab, setTab] = useState<Tab>('All')
  const [building, setBuilding] = useState(false)
  const { data, error, loading } = useLoad(async () => {
    const rows = await api.get<BriefRow[]>('/briefs')
    setBuilding(rows.some((b) => stageOf(b) === 'Building'))
    return rows
  }, [], building ? 3000 : null)

  const briefs = data ?? []
  const rows = briefs.filter((b) => inTab(tab, stageOf(b)) && (!query || b.keyword.toLowerCase().includes(query)))
  const scored = briefs.filter((b) => b.score !== null)
  const stats = [
    ['Briefs', briefs.length],
    ['At target', briefs.filter((b) => stageOf(b) === 'At target').length],
    ['With a writer', briefs.filter((b) => b.shared_with).length],
    ['Average score', scored.length ? Math.round(scored.reduce((s, b) => s + (b.score ?? 0), 0) / scored.length) : '–'],
  ] as const

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <div className="flex flex-none items-center gap-4 px-6 pb-4 pt-5">
        <h1 className="text-[20px] font-bold tracking-[-0.02em]">Briefs</h1>
        <div className="seg ml-2">{tabs.map((t) => <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}</button>)}</div>
        <button onClick={() => navigate('/briefs/new')} className="ml-auto flex h-8 items-center gap-1.5 rounded-lg border px-3 font-medium hover:bg-accent"><Plus className="size-4" />New brief</button>
      </div>
      <dl className="mx-6 grid flex-none grid-cols-4 divide-x rounded-xl border">
        {stats.map(([k, v]) => (
          <div key={k} className="px-5 py-3.5">
            <dt className="text-[12.5px] text-muted-foreground">{k}</dt>
            <dd className="mt-0.5 text-[24px] font-bold tracking-[-0.03em] tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
      {error && <div className="mx-6 mt-3"><Notice tone="over">{error.message}</Notice></div>}
      <div className="mt-3 min-h-0 flex-1 overflow-y-auto px-3 pb-4">
        <div className="flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground">
          <span className="flex-1">Keyword</span><span className="w-[120px]">Status</span><span className="w-[110px]">Writer</span><span className="w-[70px] text-right">Words</span><span className="w-[150px]">Score</span><span className="w-[104px] text-right">Updated</span>
        </div>
        {rows.map((b) => {
          const stage = stageOf(b)
          return (
            <Link key={b.id} to={`/briefs/${b.id}`} className="flex h-12 w-full items-center gap-4 rounded-[10px] px-3 text-left hover:bg-muted">
              <span className="flex min-w-0 flex-1 items-center gap-3 font-medium"><Ring value={b.score} target={b.target} /><span className="truncate">{b.keyword}</span><span className="rounded-md border px-1.5 text-[11px] font-normal leading-[18px] text-muted-foreground">{b.country}</span></span>
              <span className="w-[120px]"><span className="tag" data-status={stageTag[stage]}>{stage}</span></span>
              <span className={`w-[110px] truncate ${b.shared_with ? '' : 'text-muted-foreground'}`}>{b.shared_with ?? 'Not shared'}</span>
              <span className="w-[70px] text-right tabular-nums text-muted-foreground">{b.words ? b.words.toLocaleString('en-AU') : ''}</span>
              <span className="flex w-[150px] items-center gap-3">
                {stage === 'Building' ? <span className="truncate text-muted-foreground">{b.progress || 'Waiting to start'}…</span>
                  : stage === 'Failed' ? <span className="text-muted-foreground">Could not build</span>
                  : b.score === null ? <span className="text-muted-foreground">Not started</span> : (
                    <>
                      <span className="w-6 font-semibold tabular-nums">{b.score}</span>
                      <span className="relative h-1.5 flex-1 rounded-full bg-track">
                        <span className={`absolute inset-y-0 left-0 rounded-full ${b.score >= b.target ? 'bg-good' : 'bg-foreground'}`} style={{ width: `${b.score}%` }} />
                        <span className="absolute -top-1 h-3.5 w-0.5 rounded-full bg-muted-foreground" style={{ left: `${b.target}%` }} />
                      </span>
                    </>
                  )}
              </span>
              <span className="w-[104px] text-right text-muted-foreground">{ago(b.updated)}</span>
            </Link>
          )
        })}
        {!loading && !error && rows.length === 0 && (
          <div className="grid place-items-center gap-3 px-6 py-16 text-center">
            {briefs.length === 0 ? (
              <>
                <p className="max-w-[380px] text-muted-foreground">No briefs yet. Enter a keyword and OpenOptimize builds a brief from the pages that already rank for it.</p>
                <button onClick={() => navigate('/briefs/new')} className="flex h-9 items-center gap-2 rounded-[10px] bg-primary px-4 font-semibold text-primary-foreground hover:opacity-90"><Plus className="size-4" />New brief</button>
              </>
            ) : <p className="text-muted-foreground">No briefs match.</p>}
          </div>
        )}
      </div>
    </div>
  )
}
