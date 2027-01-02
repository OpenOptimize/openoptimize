import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FoundPages, LinksData, LinksSource, SiteChoice } from '@/lib/links'
import type { AiChoice } from '@openoptimize/scorer'
import { Link, useNavigate, useParams } from 'react-router'
import { Ellipsis, Minus, Plus } from 'lucide-react'
import { BriefExportItems } from '@/components/BriefExport'
import { ShareDialog } from '@/components/ShareDialog'
import { ChoosePages } from '@/screens/ChoosePages'
import { pagesRead } from '@/components/Pages'
import { SiteIcons } from '@/components/SiteIcon'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Building } from '@/components/Building'
import { BuildState, askAgain, CHOOSING, Workbench } from '@/components/Workbench'
import { api, ApiError } from '@/lib/api'
import { shortDate, usd } from '@/lib/format'
import { draftExtensions } from '@/lib/draft-schema'
import { DELETE_IMAGES, memberAddresses } from '@/lib/image-address'
import { runImport } from '@/lib/import'
import { Centered, useCan } from '@/lib/session'
import { useFocusFrame, useFocusMode } from '@/lib/focus'
import { useSites } from '@/lib/sites'
import { generateJSON, type JSONContent } from '@tiptap/react'
import type { HistorySource } from '@/components/History'
import { propertiesOf } from '@/lib/properties'
import type { BriefFull, Cost, DoneInfo, DraftBody, Restored, Saved, VersionFull, VersionList, VersionRow, UnsavedKept, Linkers } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useOutsideImages } from '@/lib/useOutsideImages'

/** What the brief's builds and imports have cost. Shown to those who can see usage; others see nothing. */
function BriefCost({ cost }: { cost: Cost | null | 'hidden' }) {
  if (cost === 'hidden') return null
  return (
    <div className="grid gap-0.5" aria-label="Cost of this brief">
      <div className="flex items-center justify-between"><span>Cost so far</span><span className="font-semibold tabular-nums">{cost ? usd(cost.total) : '…'}</span></div>
      {cost && <span className="text-[12.5px] text-muted-foreground">Search {usd(cost.kinds.search)} · AI answers {usd(cost.kinds.answers)} · Pages {usd(cost.kinds.pages)}</span>}
    </div>
  )
}

function More({ brief, onTarget, onRebuild, onDelete }: { brief: BriefFull; onTarget: (target: number) => void; onRebuild: () => Promise<void>; onDelete: () => void }) {
  const [starting, setStarting] = useState(false)
  const [failed, setFailed] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [cost, setCost] = useState<Cost | null | 'hidden'>(null)
  const step = (by: number) => onTarget(Math.max(1, Math.min(100, brief.target + by)))
  const rebuild = async () => {
    setStarting(true)
    setFailed('')
    try {
      await onRebuild()
    } catch (err) {
      setFailed(err instanceof ApiError ? err.message : 'Couldn’t rebuild the brief. Try again.')
      setStarting(false)
    }
  }
  const loadCost = async () => {
    try {
      const got = await api.get<Cost>(`/briefs/${brief.id}/cost`)
      // A server older than this page has no cost to give; show nothing rather than a broken line.
      setCost(typeof got?.total === 'number' && got.kinds ? got : 'hidden')
    } catch (err) {
      // Only owners see what things cost for now; anyone else just doesn't see the line.
      setCost(err instanceof ApiError && err.status === 403 ? 'hidden' : null)
    }
  }
  return (
    <Popover onOpenChange={(open) => { if (open) void loadCost(); else { setConfirm(false); setFailed('') } }}>
      <PopoverTrigger render={<button aria-label="More" title="More" className="grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground" />}><Ellipsis className="size-[18px]" /></PopoverTrigger>
      <PopoverContent align="end" className="w-72 gap-3 p-3 text-[13.5px]">
        <div className="flex items-center justify-between">
          <span>Target score</span>
          <span className="flex items-center gap-1">
            <button aria-label="Lower target" className="grid size-7 place-items-center rounded-lg border hover:bg-accent" onClick={() => step(-5)}><Minus className="size-3.5" /></button>
            <span className="w-8 text-center font-semibold tabular-nums">{brief.target}</span>
            <button aria-label="Raise target" className="grid size-7 place-items-center rounded-lg border hover:bg-accent" onClick={() => step(5)}><Plus className="size-3.5" /></button>
          </span>
        </div>
        <BriefCost cost={cost} />
        <BriefExportItems itemClass="btn justify-center" />
        <div className="grid gap-1.5">
          {brief.data && <div className="flex items-center justify-between"><span>Brief built</span><span title={`Builder ${brief.data.builder}`}>{shortDate(brief.data.fetchedAt)}</span></div>}
          <button className="btn justify-center" disabled={starting} onClick={() => void rebuild()}>{starting ? 'Starting…' : 'Rebuild brief'}</button>
          {failed
            ? <span className="text-[12.5px] text-over" role="alert">{failed}</span>
            : <span className="text-[12.5px] text-muted-foreground">Uses the same pages and the saved search. Your draft is kept, but its scores can change.</span>}
        </div>
        {confirm && <p className="text-[12.5px] text-muted-foreground">{DELETE_IMAGES}</p>}
        {confirm
          ? <button className="btn justify-center bg-(--over-bg) text-(--over-fg)" onClick={onDelete}>Delete brief and draft for good</button>
          : <button className="btn justify-center" onClick={() => setConfirm(true)}>Delete brief…</button>}
      </PopoverContent>
    </Popover>
  )
}

export function BriefEditor() {
  const { id = '' } = useParams()
  // A viewer reads; a guest writes the draft and the writer's brief; a member also changes the brief.
  const can = useCan()
  const writes = can('write')
  const changes = can('change')
  const navigate = useNavigate()
  const [every, setEvery] = useState<number | null>(2000)
  const { data: loaded, fresh, error, set: setLoaded, change: changeLoaded } = useLoad(async () => {
    const b = await api.get<BriefFull>(`/briefs/${id}`)
    setEvery(askAgain(b.status, changes))
    return b
  }, [id], every)
  // Moving to another brief keeps the last one loaded until the new one arrives. It is never shown
  // under the new address, where its saves, uploads and actions would go to the other brief, nor
  // when coming back to it, when a newer copy is on its way.
  const brief = loaded && fresh && loaded.id.toLowerCase() === id.toLowerCase() ? loaded : null
  // The brief whose building screen is up. It stays up once the build is done until what was typed
  // there is saved, and only it takes it down.
  const [setUp, setSetUp] = useState<string | null>(null)
  // Counts the times it was taken down. A brief that is building again by then gets a fresh one:
  // the last one gave up what it had not saved, and takes no more.
  const [opened, setOpened] = useState(0)
  const [deleted, setDeleted] = useState<string | null>(null)
  const unbuilt = brief !== null && (brief.status === 'queued' || brief.status === 'building' || brief.status === 'failed')
  useEffect(() => { if (unbuilt && writes) setSetUp(id) }, [unbuilt, writes, id])
  // An answer to something done on a brief that has since been left is not for this one.
  const here = useRef(id)
  here.current = id
  const set = useCallback((b: BriefFull) => { if (b.id.toLowerCase() === here.current.toLowerCase()) setLoaded(b) }, [setLoaded])

  // Changes to the brief's terms, targets and target score go one at a time. Each answer is the whole brief, so
  // one that arrived late would undo a newer change on screen.
  const lastChange = useRef<Promise<unknown>>(Promise.resolve())
  const inTurn = useCallback((change: () => Promise<void>) => {
    const next = lastChange.current.then(change, change)
    lastChange.current = next
    return next
  }, [])

  const save = useCallback((draft: DraftBody, revision: number) => api.put<Saved>(`/briefs/${id}/draft`, { ...draft, revision }), [id])
  const keepUnsaved = useCallback((draft: DraftBody, revision: number) => api.post<UnsavedKept>(`/briefs/${id}/draft/unsaved`, { ...draft, revision }), [id])
  const chooseFacts = useCallback((facts: string[], choice: AiChoice | null) => api.put<{ facts_ticked: string[]; facts_missing: string[] }>(`/briefs/${id}/draft/facts/choice`, { facts, choice }), [id])
  const ignoreFacts = useCallback((facts: string[], ignored: boolean) => api.put<{ facts_ignored: string[] }>(`/briefs/${id}/draft/facts/ignored`, { facts, ignored }), [id])
  const reads = can('manage')
  const siteId = brief?.site?.id
  // Asked for again when the brief's site changes: they are that site's pages. And each time one is chosen, as another
  // tab may have changed it since this screen loaded.
  const [chosen, setChosen] = useState(0)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const linkPages = useMemo<LinksSource>(() => ({
    load: () => api.get<LinksData>(`/briefs/${id}/link-targets`),
    skip: (address, skipped) => api.put<{ skipped: string[] }>(`/briefs/${id}/draft/links-skipped`, { address, skipped }),
    find: (words, any) => api.get<FoundPages>(`/briefs/${id}/link-pages?q=${encodeURIComponent(words)}${any ? '&any_word=true' : ''}`),
    linkers: can('see_all') ? () => api.get<Linkers>(`/briefs/${id}/linkers`) : undefined,
    pagesAt: reads ? (site) => `/sites/${site}/pages` : undefined,
  }), [id, reads, siteId, chosen])
  const { sites } = useSites()
  const siteChoice = useMemo<SiteChoice | undefined>(() => {
    if (!changes || !sites) return undefined
    const say = (change: { site: string | null } | { page: string | null }) => inTurn(async () => {
      const { site, bring_in } = await api.patch<BriefFull>(`/briefs/${id}`, change)
      changeLoaded((b) => (b.id.toLowerCase() === id.toLowerCase() ? { ...b, site, bring_in } : b))
    })
    return { sites, choose: (site) => say({ site }).then(() => setChosen((n) => n + 1)), forPage: (page) => say({ page }) }
  }, [changes, sites, id, inTurn, changeLoaded])
  const history = useMemo<HistorySource>(() => {
    const at = `/briefs/${id}/versions`
    return {
      list: (only, before) => api.get<VersionList>(`${at}?key=${only === 'key'}${before ? `&before=${before}` : ''}`),
      read: (version) => api.get<VersionFull>(`${at}/${version}`),
      nameDraft: (name, revision) => api.post<VersionRow>(at, { name, revision }),
      name: (version, name) => api.put<VersionRow>(`${at}/${version}/name`, { name }),
      restore: (version, parts, revision) => api.post<Restored>(`${at}/${version}/restore`, { parts, revision }),
      current: async () => {
        const { draft } = await api.get<BriefFull>(`/briefs/${id}`)
        return { doc: draft.doc, words: draft.words, title: draft.seo_title, description: draft.description, slug: draft.slug ?? '', props: propertiesOf(draft.properties), ticked: draft.facts_ticked ?? [], missing: draft.facts_missing ?? [] }
      },
    }
  }, [id])
  const setDone = useCallback((done: boolean, revision?: number) => api.put<{ done: DoneInfo | null }>(`/briefs/${id}/done`, { done, revision }), [id])
  const saveWriterBrief = useCallback((doc: JSONContent, revision: number) => api.put<{ revision: number }>(`/briefs/${id}/writer-brief`, { doc, revision }), [id])
  // Each image's address for outside the app, for this brief alone: the brief's own, and any uploaded since it loaded.
  const { known, learn } = useOutsideImages(id.toLowerCase(), brief?.images)
  // In remembered focus mode the frame stays out of the way while the draft loads, rather than show and then go.
  const [focusRemembered] = useFocusMode()
  useFocusFrame(focusRemembered && !brief && !error)
  const addresses = useMemo(() => memberAddresses(window.location.origin, known, changes, brief?.draft_images), [known, changes, brief?.draft_images])
  const sendImage = useCallback(async (file: File) => {
    const made = await api.upload<{ id: string; url: string; outside: string }>(`/briefs/${id}/uploads`, file)
    learn({ [made.id]: made.outside })
    return made.url
  }, [id, learn])
  const maxUpload = brief?.max_upload_bytes
  const upload = useMemo(() => (maxUpload ? { send: sendImage, maxBytes: maxUpload } : undefined), [sendImage, maxUpload])
  const remove = async (gone?: () => void) => { await api.delete(`/briefs/${id}`); gone?.(); navigate('/briefs') }

  if (deleted === id) return <div className="card h-full"><Centered>That brief does not exist.</Centered></div>
  if (error && !brief) return <div className="card h-full"><Centered>{error.status === 404 ? 'That brief does not exist.' : error.message}</Centered></div>
  if (!brief) return <div className="card h-full"><Centered>Loading…</Centered></div>

  if (writes && (unbuilt || setUp === id)) {
    return (
      <Building
        key={`${brief.id} ${opened}`} brief={brief} changes={changes} addresses={addresses} saveInstructions={saveWriterBrief}
        onOpen={(b) => { setSetUp(null); setOpened((n) => n + 1); set(b); setEvery(askAgain(b.status, changes)) }} onGone={() => setDeleted(id)} onDelete={remove}
      >
        <button className="flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90" onClick={async () => { set(await api.post<BriefFull>(`/briefs/${id}/retry`)); setEvery(2000) }}>Try again</button>
      </Building>
    )
  }

  if (brief.status === 'choosing') {
    if (!changes) return <BuildState keyword={brief.keyword} status={brief.status} progress={CHOOSING} error={brief.error} />
    return <SiteIcons from={`/briefs/${brief.id}/site-icons`}><ChoosePages brief={brief} onChosen={(b) => { set(b); setEvery(2000) }} onDelete={() => void remove()} /></SiteIcons>
  }

  if (brief.status !== 'ready' || !brief.data) {
    return <BuildState keyword={brief.keyword} status={brief.status} progress={brief.progress} error={brief.error} />
  }

  const rebuild = async (urls: string[], added: string[] = [], unticked: string[] = []) => { set(await api.post<BriefFull>(`/briefs/${id}/pages`, { urls, added, unticked })); setEvery(2000) }
  const { data } = brief
  const readImport = async (url: string, onProgress: (text: string) => void, signal: AbortSignal) => {
    const { html, title, description, slug, socialTitle, socialDescription } = await runImport(brief.id, url, onProgress, undefined, signal)
    return { doc: generateJSON(html, draftExtensions()) as JSONContent, meta: { title, description }, slug, social: { title: socialTitle, description: socialDescription } }
  }
  const blank = (brief.draft.doc.content ?? []).every(
    (node) => (node.type === 'heading' || node.type === 'paragraph') && !node.content?.length,
  )

  return (
    <SiteIcons key={brief.id} from={`/briefs/${brief.id}/site-icons`}><Workbench
      keepAs={brief.id}
      keepUnsaved={keepUnsaved}
      brief={brief.data}
      keyword={brief.keyword}
      host={brief.site?.host}
      siteName={brief.site?.name}
      target={brief.target}
      draft={brief.draft}
      canEdit={writes}
      save={save}
      readImport={blank && changes ? readImport : undefined}
      bringIn={blank && changes ? brief.bring_in : null}
      upload={writes ? upload : undefined}
      addresses={addresses}
      writerBrief={{ ...brief.writer_brief, canEdit: writes, save: saveWriterBrief, readAs: brief.id }}
      chooseFacts={writes ? chooseFacts : undefined} ignoreFacts={writes ? ignoreFacts : undefined}
      linkPages={linkPages}
      siteChoice={siteChoice}
      ai={{ weights: brief.ai_weights, pages: brief.ai_pages, checks: brief.can_check ? brief.id : undefined }}
      done={writes ? { set: setDone } : undefined}
      wordpress={can('see_all') ? { briefId: brief.id, manages: can('manage') } : undefined}
      history={changes ? history : undefined}
      pages={changes ? { error: brief.error, rebuild } : undefined}
      edit={changes ? {
        added: brief.terms_added,
        set: (off, added) => inTurn(async () => {
          const next = await api.put<BriefFull>(`/briefs/${id}/terms`, { off, added })
          set(next)
          if (next.status !== 'ready') setEvery(2000)
        }),
        setTargets: (change) => inTurn(async () => set(await api.patch<BriefFull>(`/briefs/${id}/targets`, change))),
      } : undefined}
      crumb={<><Link to="/briefs" className="text-muted-foreground hover:text-foreground">Briefs</Link><span className="text-muted-foreground opacity-50">/</span></>}
      actions={changes ? <>
        <More brief={brief} onTarget={(wanted) => inTurn(async () => {
          const { target } = await api.patch<BriefFull>(`/briefs/${id}`, { target: wanted })
          // Only the target: the rest may have changed since it was asked for.
          changeLoaded((b) => (b.id === brief.id ? { ...b, target } : b))
        })} onRebuild={() => rebuild(pagesRead(data))} onDelete={() => void remove()} />
        <ShareDialog briefId={brief.id} keyword={brief.keyword} />
      </> : undefined}
    /></SiteIcons>
  )
}
