import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ArrowDown, ArrowUp, ChevronDown, Copy, FolderCog, Pencil, Plus, Tags, Trash2 } from 'lucide-react'
import { FilingDialog, GroupLine, OrganizeDialog, useGroups } from '@/components/Groups'
import { Notice } from '@/components/Head'
import { Ring } from '@/components/Ring'
import { Actions, Details, Heads, Label, Row, Rows } from '@/components/Rows'
import { Blank, Foot, primary } from '@/components/site/bits'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { ago } from '@/lib/format'
import { stageOf, stageTag } from '@/lib/status'
import type { BriefFull, BriefPage, BriefRow, BriefSort, BriefState } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useTitle } from '@/lib/page'
import { useCan } from '@/lib/session'
import { DELETE_IMAGES } from '@/lib/image-address'

const PAGE_SIZE = 50
const states: [BriefState | '', string][] = [['', 'All'], ['building', 'Building'], ['choosing', 'Choose pages'], ['ready', 'Ready'], ['failed', 'Failed'], ['done', 'Done']]
const sorts: [BriefSort, string][] = [['updated', 'Last edited'], ['created', 'Created'], ['keyword', 'Keyword'], ['score', 'Score']]

const act = 'grid size-7 place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground narrow:w-10'

type Action = { kind: 'duplicate' | 'delete'; brief: BriefRow }

/** A menu for the list's toolbar, with its chevron inside the same padding as the buttons beside it. */
function Menu({ className = '', ...props }: React.ComponentProps<'select'>) {
  return (
    <span className={`relative flex ${className}`}>
      <select {...props} className="select h-8 w-full min-w-0 rounded-lg border text-foreground" />
      <ChevronDown aria-hidden className="pointer-events-none absolute right-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
    </span>
  )
}

export function Briefs() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const q = (params.get('q') ?? '').trim()
  const state = (states.find(([v]) => v === params.get('state'))?.[0] ?? '') as BriefState | ''
  const sort = (sorts.find(([v]) => v === params.get('sort'))?.[0] ?? 'updated') as BriefSort
  // Names read A to Z and everything else newest or highest first, unless the person flips it.
  const defaultDir = sort === 'keyword' ? 'asc' : 'desc'
  const dir = params.get('dir') === 'asc' || params.get('dir') === 'desc' ? params.get('dir')! : defaultDir
  const page = Math.max(1, Number(params.get('page')) || 1)
  const folder = params.get('folder') ?? ''
  const tag = params.get('tag') ?? ''

  // Wait for a pause in typing so each keystroke does not search.
  const [search, setSearch] = useState(q)
  useEffect(() => {
    const t = window.setTimeout(() => setSearch(q), 200)
    return () => window.clearTimeout(t)
  }, [q])

  const [building, setBuilding] = useState(false)
  const [action, setAction] = useState<Action | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [organizing, setOrganizing] = useState(false)
  const [filing, setFiling] = useState<BriefRow | null>(null)
  // Viewers and guests read; renaming, filing, copying and deleting are for members and up.
  const can = useCan()
  const changes = can('change')
  const guest = !can('see_all')
  const groups = useGroups(!guest)

  const query = new URLSearchParams({ sort, direction: dir, page: String(page), page_size: String(PAGE_SIZE) })
  if (search) query.set('q', search)
  if (state) query.set('state', state)
  if (folder) query.set('folder', folder)
  if (tag) query.set('tag', tag)
  const key = query.toString()
  const { data, error, loading, reload } = useLoad(async () => {
    const result = await api.get<BriefPage>(`/briefs?${key}`)
    setBuilding(result.counts.building > 0)
    // Which question this answers, so the page is only clamped from an answer to the current one.
    return { ...result, key }
  }, [key], building ? 3000 : null)

  const change = (next: Record<string, string>) => {
    const copy = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) {
      if (v) copy.set(k, v)
      else copy.delete(k)
    }
    setParams(copy, { replace: true })
  }
  // Any change to what is shown starts again from the first page.
  const refine = (next: Record<string, string>) => change({ page: '', ...next })

  // A folder or tag deleted while the list was showing it: show everything again.
  const folderGone = groups.loaded.folders && folder !== '' && folder !== 'none' && !groups.folders.some((f) => f.id === folder)
  const tagGone = groups.loaded.tags && tag !== '' && !groups.tags.some((t) => t.id === tag)
  const regroup = async () => {
    await Promise.all([groups.reload(), reload()])
  }

  const rows = data?.items ?? []
  const counts = data?.counts
  const stats = data?.stats
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  // One change to the address, so neither undoes the other. A folder or tag deleted while
  // the list was showing it: show everything again, from the first page. Otherwise, filing
  // or deleting the last brief on the last page: go back to the page that is now last.
  const overrun = data !== null && data.key === key && page > pages
  useEffect(() => {
    if (folderGone || tagGone) refine({ folder: folderGone ? '' : folder, tag: tagGone ? '' : tag })
    else if (overrun) change({ page: pages > 1 ? String(pages) : '' })
  }, [folderGone, tagGone, overrun])
  const cards = [
    ['Briefs', stats?.briefs ?? '–'],
    ['At target', stats?.at_target ?? '–'],
    ['With a writer', stats?.with_writer ?? '–'],
    ['Average score', stats ? (stats.average_score ?? '–') : '–'],
  ] as const

  const rename = async (b: BriefRow, title: string) => {
    setRenaming(null)
    if (title.trim() === b.title) return
    try {
      await api.patch(`/briefs/${b.id}`, { title })
      await reload()
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Could not rename the brief.')
    }
  }
  const confirm = async () => {
    if (!action) return
    const { kind, brief } = action
    try {
      if (kind === 'delete') {
        await api.delete(`/briefs/${brief.id}`)
        setAction(null)
        await reload()
      } else {
        const copy = await api.post<BriefFull>(`/briefs/${brief.id}/duplicate`)
        setAction(null)
        navigate(`/briefs/${copy.id}`)
      }
    } catch (e) {
      setAction(null)
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
  }

  useTitle('Briefs')

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <div className="flex flex-none flex-wrap items-center gap-x-4 gap-y-3 px-6 pb-4 pt-5 max-sm:gap-y-2.5 max-sm:px-4 max-sm:pt-4">
        <h1 className="text-[20px] font-bold tracking-[-0.02em]">Briefs</h1>
        <div className="seg ml-2 max-lg:order-last max-lg:ml-0">
          {states.map(([value, label]) => (
            <button key={label} aria-pressed={state === value} onClick={() => refine({ state: value })}>
              {label}{counts ? <span className="ml-1.5 tabular-nums opacity-60">{counts[value || 'all']}</span> : null}
            </button>
          ))}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2 max-sm:ml-0 max-sm:w-full">
          {!guest && <div className="flex items-center gap-2 max-sm:w-full">
            <Menu className="max-w-[180px] max-sm:min-w-0 max-sm:max-w-none max-sm:flex-1" aria-label="Folder" value={folder} onChange={(e) => refine({ folder: e.target.value })}>
              <option value="">All folders</option>
              <option value="none">No folder</option>
              {groups.folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              {/* The folders did not load: still show that one is picked, so it can be cleared. */}
              {folder && folder !== 'none' && !groups.folders.some((f) => f.id === folder) && <option value={folder}>This folder</option>}
            </Menu>
            <Menu className="max-w-[160px] max-sm:min-w-0 max-sm:max-w-none max-sm:flex-1" aria-label="Tag" value={tag} onChange={(e) => refine({ tag: e.target.value })}>
              <option value="">All tags</option>
              {groups.tags.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              {tag && !groups.tags.some((t) => t.id === tag) && <option value={tag}>This tag</option>}
            </Menu>
            {changes && <button aria-label="Folders and tags" title="Folders and tags" onClick={() => setOrganizing(true)} className="grid size-8 flex-none place-items-center rounded-lg border hover:bg-accent"><FolderCog className="size-4" /></button>}
          </div>}
          <label className="flex items-center gap-2 text-muted-foreground">
            Sort
            <Menu aria-label="Sort by" value={sort} onChange={(e) => refine({ sort: e.target.value === 'updated' ? '' : e.target.value, dir: '' })}>
              {sorts.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Menu>
          </label>
          <button aria-label={dir === 'asc' ? 'Ascending. Switch to descending' : 'Descending. Switch to ascending'} onClick={() => refine({ dir: dir === 'asc' ? 'desc' : 'asc' })} className="grid size-8 flex-none place-items-center rounded-lg border hover:bg-accent">
            {dir === 'asc' ? <ArrowUp className="size-4" /> : <ArrowDown className="size-4" />}
          </button>
          {changes && <button onClick={() => navigate('/briefs/new')} className="flex h-8 flex-none items-center gap-1.5 whitespace-nowrap rounded-lg border px-3 font-medium hover:bg-accent max-sm:ml-auto"><Plus className="size-4" />New brief</button>}
        </div>
      </div>
      {error && !data ? (
        <div className="min-h-0 flex-1 overflow-y-auto"><Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank></div>
      ) : <>
      <dl className="mx-6 grid flex-none grid-cols-4 divide-x rounded-xl border max-sm:mx-4 max-sm:grid-cols-2 max-sm:divide-x-0">
        {cards.map(([k, v], i) => (
          <div key={k} className={`px-5 py-3.5 max-sm:px-3.5 max-sm:py-2.5 ${i % 2 === 1 ? 'max-sm:border-l' : ''} ${i >= 2 ? 'max-sm:border-t' : ''}`}>
            <dt className="text-[12.5px] text-muted-foreground">{k}</dt>
            <dd className="mt-0.5 text-[24px] font-bold tracking-[-0.03em] tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
      {(error || problem) && <div className="mx-6 mt-3 max-sm:mx-4"><Notice tone="over">{error?.message ?? problem}</Notice></div>}
      <Rows label="Briefs list" room={980} className="mt-3 min-h-0 flex-1 overflow-auto px-3 pb-4">
        <Heads>
          {/* Each heading starts where its values' text starts: past the ring, inside the status pill. */}
          <span data-col="keyword" className="flex-1 pl-7">Keyword</span><span data-col="status" className="w-[120px] pl-2.5">Status</span><span data-col="writer" className="w-[110px]">Writer</span><span data-col="words" className="w-[70px] text-right">Words</span><span data-col="score" className="ml-4 w-[150px]">Score</span><span data-col="updated" className="w-[104px] text-right">Updated</span><span className="w-[112px]" />
        </Heads>
        {rows.map((b) => {
          const stage = stageOf(b)
          const name = b.title || b.keyword
          const keyword = name !== b.keyword ? b.keyword : null
          const writer = b.shared_with ?? 'Not shared'
          const words = b.words.toLocaleString('en-AU')
          const updated = ago(b.updated)
          const scoreDetail = stage === 'Building' ? `${b.progress || 'Waiting to start'}…`
            : stage === 'Failed' ? 'Could not build'
            : b.score === null ? (b.started ? 'Score unavailable' : 'Not started') : null
          const grouped = [b.folder ? `in ${b.folder.name}` : null, b.tags.length ? `tagged ${b.tags.map((t) => t.name).join(', ')}` : null]
          const rowLabel = [name, keyword, b.country, ...grouped, stage, writer, `${words} ${b.words === 1 ? 'word' : 'words'}`,
            scoreDetail ?? `score ${b.score}`, `updated ${updated}`].filter(Boolean).join(', ')
          const isRenaming = renaming === b.id
          return (
            <Row key={b.id} className="group focus-within:bg-muted">
              {isRenaming ? (
                <span className="flex min-w-0 flex-1 items-center gap-3">
                  <Ring value={b.score} target={b.target} />
                  <input
                    autoFocus
                    defaultValue={name}
                    maxLength={120}
                    aria-label={`Name for ${b.keyword}`}
                    placeholder={b.keyword}
                    onFocus={(e) => e.currentTarget.select()}
                    onBlur={(e) => void rename(b, e.currentTarget.value === b.keyword ? '' : e.currentTarget.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') e.currentTarget.blur()
                      if (e.key === 'Escape') setRenaming(null)
                    }}
                    className="h-8 min-w-0 flex-1 rounded-lg border bg-background px-2 font-medium outline-none focus:ring-2 focus:ring-ring"
                  />
                </span>
              ) : (
                <Link to={`/briefs/${b.id}`} aria-label={rowLabel} className="flex min-w-0 flex-1 items-center gap-3 font-medium after:absolute after:inset-0 after:content-['']">
                  <Ring value={b.score} target={b.target} />
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="flex min-w-0 items-center gap-3 narrow:flex-wrap narrow:gap-x-2 narrow:gap-y-0.5 narrow:*:max-w-full">
                      <span data-col="keyword" className="truncate">{name}</span>
                      {keyword && <span className="truncate text-[12.5px] font-normal text-muted-foreground">{keyword}</span>}
                      <span className="rounded-md border px-1.5 text-[11px] font-normal leading-[18px] text-muted-foreground">{b.country}</span>
                    </span>
                    <GroupLine brief={b} />
                  </span>
                </Link>
              )}
              <span data-col="score" className="order-2 ml-4 flex w-[150px] items-center narrow:order-none narrow:ml-0 narrow:w-auto narrow:max-w-[45%]">
                {scoreDetail !== null ? <span aria-hidden={!isRenaming} className="truncate text-muted-foreground">{scoreDetail}</span>
                  : b.score !== null && (
                    <span aria-hidden={!isRenaming} className="flex flex-1 items-center gap-3">
                      <span className="w-6 font-semibold tabular-nums narrow:w-auto">{b.score}</span>
                      <span className="relative h-1.5 flex-1 rounded-full bg-track narrow:hidden">
                        <span className={`absolute inset-y-0 left-0 rounded-full ${b.score >= b.target ? 'bg-good' : 'bg-foreground'}`} style={{ width: `${b.score}%` }} />
                        <span className="absolute -top-1 h-3.5 w-0.5 rounded-full bg-muted-foreground" style={{ left: `${b.target}%` }} />
                      </span>
                    </span>
                  )}
              </span>
              <Details>
                <span aria-hidden={!isRenaming} className="order-1 w-[120px]"><span data-col="status" className="tag" data-status={stageTag[stage]}>{stage}</span></span>
                <span data-col="writer" aria-hidden={!isRenaming} className={`order-1 w-[110px] truncate ${b.shared_with ? '' : 'text-muted-foreground'}`}>{writer}</span>
                <span data-col="words" aria-hidden={!isRenaming} className="order-1 w-[70px] text-right tabular-nums text-muted-foreground narrow:empty:hidden">{b.words ? <>{words}<Label> {b.words === 1 ? 'word' : 'words'}</Label></> : ''}</span>
                <span data-col="updated" aria-hidden={!isRenaming} className="order-3 w-[104px] text-right text-muted-foreground">{updated}</span>
              </Details>
              {changes && <Actions className="relative z-10 w-[112px] gap-0.5 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 narrow:-mr-2 narrow:gap-0 narrow:opacity-100 [@media(hover:none)]:opacity-100">
                <button aria-label={`Folder and tags for ${name}`} title="Folder and tags" onClick={() => setFiling(b)} className={act}><Tags className="size-3.5" /></button>
                <button aria-label={`Rename ${name}`} title="Rename" onClick={() => setRenaming(b.id)} className={act}><Pencil className="size-3.5" /></button>
                {b.status === 'ready' && <button aria-label={`Duplicate ${name}`} title="Duplicate" onClick={() => setAction({ kind: 'duplicate', brief: b })} className={act}><Copy className="size-3.5" /></button>}
                <button aria-label={`Delete ${name}`} title="Delete" onClick={() => setAction({ kind: 'delete', brief: b })} className={act}><Trash2 className="size-3.5" /></button>
              </Actions>}
              {!changes && <span className="order-4 w-[112px] narrow:hidden" />}
            </Row>
          )
        })}
        {!loading && !error && rows.length === 0 && (
          <div className="grid place-items-center gap-3 px-6 py-16 text-center">
            {(counts?.all ?? 0) === 0 && !search && !state && !folder && !tag ? (
              <>
                <p className="max-w-[380px] text-muted-foreground">{guest ? 'No briefs have been given to you in this workspace yet.'
                  : changes ? 'No briefs yet. Enter a keyword and OpenOptimize builds a brief from the pages that already rank for it.' : 'No briefs yet.'}</p>
                {changes && <button onClick={() => navigate('/briefs/new')} className={primary}><Plus className="size-4" />New brief</button>}
              </>
            ) : <p className="text-muted-foreground">No briefs match.</p>}
          </div>
        )}
      </Rows>
      </>}
      {data && <Foot total={data.total} page={page} size={data.page_size} set={(n) => change({ page: n > 1 ? String(n) : '' })} />}
      <OrganizeDialog open={organizing} onOpenChange={setOrganizing} folders={groups.folders} tags={groups.tags} onChange={regroup} />
      <FilingDialog brief={filing} folders={groups.folders} tags={groups.tags} onClose={() => setFiling(null)} onSaved={regroup} onGroupsChanged={groups.reload} />
      <Dialog open={action !== null} onOpenChange={(open) => !open && setAction(null)}>
        <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[420px]">
          <DialogHeader>
            <DialogTitle className="text-[16px] font-semibold">{action?.kind === 'delete' ? 'Delete this brief?' : 'Duplicate this brief?'}</DialogTitle>
            <DialogDescription className="text-[13.5px]">
              {action?.kind === 'delete'
                ? `"${action.brief.title || action.brief.keyword}", its draft and its share links will be deleted. ${DELETE_IMAGES} This cannot be undone.`
                : `Makes a copy of "${action?.brief.title || action?.brief.keyword}" with the same brief and settings and an empty draft. It does not search again, so it costs nothing.`}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <button onClick={() => setAction(null)} className="h-8 rounded-lg border px-3 font-medium hover:bg-accent">Cancel</button>
            <button onClick={() => void confirm()} className={`h-8 rounded-lg px-3 font-semibold text-primary-foreground hover:opacity-90 ${action?.kind === 'delete' ? 'bg-destructive' : 'bg-primary'}`}>{action?.kind === 'delete' ? 'Delete' : 'Duplicate'}</button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
