import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { blocksFromDoc, score, type PageMeta, type Weights } from '@openoptimize/scorer'
import { ArrowLeft, ExternalLink, Moon, RefreshCw, Sun, Unlink } from 'lucide-react'
import { AddonApiError, fetchSharedBrief, syncSharedDraft } from './api'
import { draftHasContent, snapshotFingerprint, snapshotToDoc } from './convert'
import { CustomWeightsTag, OutlinePanel, ScoreEvidence, ServerDraftPanel, TermEvidence } from './Evidence'
import { MetaPanel, metaSummary } from './MetaFields'
import { WriterBrief } from './WriterBrief'
import { isCustomWeights, LOOP_SMALL, pct, pts, rangeText, shortDateTime, termHint, tierLabel, tiers, type ScoredTerm } from './format'
import { createHostBridge, getPreviewText, NO_ARTICLE_TAB, PREVIEW_CHANGE_EVENT, setPreviewText } from './host'
import { outlineOf } from './outline'
import { parseShareLink, type ParsedShareLink } from './share-link'
import type { DocSnapshot, DraftSnapshot, HostBridge, SharedBriefResponse } from './types'

const POLL_MS = 2500

type ConflictState = {
  serverDraft: DraftSnapshot | null
  fetchError?: string
  // This Doc has never synced with the link, and the brief already has a draft.
  firstConnection?: boolean
}

type Connection = {
  link: ParsedShareLink
  docId: string | null
  syncedRevision: number
  latestRevision: number
  saving: boolean
}

type SyncState =
  | { kind: 'idle' }
  | { kind: 'saving' }
  | { kind: 'saved'; score: number | null; weights: Weights | null | undefined; imagesLeft: number }
  | { kind: 'error'; message: string }

const NO_META: PageMeta = { title: '', description: '' }

function metaOf(draft: DraftSnapshot): PageMeta {
  return { title: draft.seo_title ?? '', description: draft.description ?? '' }
}

function readFailureMessage(err: unknown): string {
  const detail = err instanceof Error && err.message.trim() ? ` (${err.message.trim()})` : ''
  return `Could not read this Google Doc${detail}, so nothing was saved. Try again.`
}

function BrandMark() {
  return (
    <span className="grid size-6 flex-none place-items-center rounded-md bg-(--panel) border">
      <svg viewBox="0 0 32 32" className="size-4 text-(--brand)" aria-hidden="true">
        <path d={LOOP_SMALL} fill="currentColor" />
      </svg>
    </span>
  )
}

export function Sidebar({ host }: { host: HostBridge }) {
  const [theme, setTheme] = useState<'light' | 'dark'>('light')
  const [linkInput, setLinkInput] = useState('')
  const [linkError, setLinkError] = useState('')
  const [activeLink, setActiveLink] = useState<ParsedShareLink | null>(null)
  const [booting, setBooting] = useState(true)
  const [loadingBrief, setLoadingBrief] = useState(false)
  const [briefResponse, setBriefResponse] = useState<SharedBriefResponse | null>(null)
  const [conflict, setConflict] = useState<ConflictState | null>(null)
  const [snapshot, setSnapshot] = useState<DocSnapshot | null>(null)
  const [openView, setOpenView] = useState<string | null>(null)
  const [filter, setFilter] = useState<'all' | 'todo'>('all')
  const [syncState, setSyncState] = useState<SyncState>({ kind: 'idle' })
  const [meta, setMeta] = useState<PageMeta>(NO_META)
  // Set when the Doc has nothing to score, such as when its article tab was removed.
  const [docError, setDocError] = useState<string | null>(null)

  const activeConnection = useRef<Connection | null>(null)
  const lastFingerprint = useRef('')
  const readSeq = useRef(0)
  const appliedReadSeq = useRef(0)
  // Until the writer edits one here, each field follows what OpenOptimize last saved. They are
  // tracked apart so editing the title never holds back a newer description from the web.
  const metaEdited = useRef({ title: false, description: false })
  const currentMeta = useRef<PageMeta>(NO_META)

  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])

  const readDocument = useCallback(async (connection: Connection) => {
    const seq = ++readSeq.current
    const snap = await host.readDocument()
    if (snap.docId !== connection.docId) throw new Error('The active Google Doc changed.')
    if (activeConnection.current === connection && seq > appliedReadSeq.current) {
      appliedReadSeq.current = seq
      setDocError(null)
      const fingerprint = snapshotFingerprint(snap)
      if (fingerprint !== lastFingerprint.current) {
        lastFingerprint.current = fingerprint
        setSnapshot(snap)
      }
    }
    return snap
  }, [host])

  const refreshDoc = useCallback(async () => {
    const connection = activeConnection.current
    if (!connection) return
    try {
      await readDocument(connection)
    } catch (err) {
      // Keep the last score if a background read fails, unless the Doc no longer has an article.
      if (activeConnection.current === connection && err instanceof Error && err.message === NO_ARTICLE_TAB) {
        lastFingerprint.current = ''
        setSnapshot(null)
        setDocError(err.message)
      }
    }
  }, [readDocument])

  const connectWithLink = useCallback(
    async (link: ParsedShareLink, persist: boolean) => {
      const connection: Connection = { link, docId: null, syncedRevision: 0, latestRevision: 0, saving: false }
      activeConnection.current = connection
      setLoadingBrief(true)
      setLinkError('')
      try {
        const [shared, snap] = await Promise.all([fetchSharedBrief(link), host.readDocument()])
        if (activeConnection.current !== connection) return
        const acknowledged = shared.can_edit
          ? await host.rememberDraftRevision(snap.docId, link.canonicalUrl, shared.draft.revision, false)
          : shared.draft.revision
        if (activeConnection.current !== connection) return
        // A Doc that has never synced with this link must not adopt a draft written elsewhere,
        // or its first Sync would replace that draft without asking.
        const firstConnection = acknowledged === null && draftHasContent(shared.draft.doc)
        const revision = acknowledged ?? shared.draft.revision
        if (persist) await host.setLinkedBriefUrl(link.canonicalUrl)
        if (activeConnection.current !== connection) return

        connection.docId = snap.docId
        connection.syncedRevision = revision
        connection.latestRevision = shared.draft.revision
        lastFingerprint.current = snapshotFingerprint(snap)
        setActiveLink(link)
        setSnapshot(snap)
        setBriefResponse(shared)
        metaEdited.current = { title: false, description: false }
        currentMeta.current = metaOf(shared.draft)
        setMeta(currentMeta.current)
        setConflict(
          firstConnection
            ? { serverDraft: shared.draft, firstConnection: true }
            : shared.draft.revision !== revision
              ? { serverDraft: shared.draft }
              : null,
        )
      } catch (err) {
        if (activeConnection.current === connection) {
          setLinkError(err instanceof Error ? err.message : 'Could not load that brief.')
        }
      } finally {
        if (activeConnection.current === connection) setLoadingBrief(false)
      }
    },
    [host],
  )

  const applySharedBrief = useCallback((connection: Connection, shared: SharedBriefResponse, conflicted = false) => {
    // A read can return after a save or another read has already seen a newer revision.
    if (shared.draft.revision < connection.latestRevision) return
    connection.latestRevision = shared.draft.revision
    const hasNewerDraft = shared.draft.revision !== connection.syncedRevision
    setBriefResponse(shared)
    const server = metaOf(shared.draft)
    const edited = metaEdited.current
    const next = {
      title: edited.title ? currentMeta.current.title : server.title,
      description: edited.description ? currentMeta.current.description : server.description,
    }
    if (next.title !== currentMeta.current.title || next.description !== currentMeta.current.description) {
      currentMeta.current = next
      setMeta(next)
    }
    setConflict((prev) =>
      conflicted || prev !== null || hasNewerDraft
        ? { serverDraft: shared.draft, firstConnection: !conflicted && !hasNewerDraft && prev?.firstConnection }
        : null,
    )
  }, [])

  const reloadBrief = useCallback(async () => {
    const connection = activeConnection.current
    if (!connection) return
    setLoadingBrief(true)
    try {
      const [shared] = await Promise.all([fetchSharedBrief(connection.link), refreshDoc()])
      if (activeConnection.current !== connection) return
      applySharedBrief(connection, shared)
      setSyncState((prev) => (prev.kind === 'error' ? { kind: 'idle' } : prev))
    } catch (err) {
      if (activeConnection.current === connection && !connection.saving) {
        setSyncState({
          kind: 'error',
          message: err instanceof Error ? err.message : 'Could not reload this brief.',
        })
      }
    } finally {
      if (activeConnection.current === connection) setLoadingBrief(false)
    }
  }, [applySharedBrief, refreshDoc])

  useEffect(() => {
    let cancelled = false
    const init = async () => {
      try {
        const savedUrl = await host.getLinkedBriefUrl()
        if (cancelled || !savedUrl) return
        setLinkInput(savedUrl)
        const parsed = parseShareLink(savedUrl)
        if (!parsed) return
        await connectWithLink(parsed, false)
      } finally {
        if (!cancelled) setBooting(false)
      }
    }
    void init()
    return () => {
      cancelled = true
      activeConnection.current = null
    }
  }, [connectWithLink, host])

  useEffect(() => {
    if (!activeLink || briefResponse?.status !== 'ready') return
    let reading = false
    const tick = async () => {
      if (document.hidden || reading) return
      reading = true
      try {
        await refreshDoc()
      } finally {
        reading = false
      }
    }
    const timer = window.setInterval(() => void tick(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [activeLink, briefResponse?.status, refreshDoc])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenView(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const handleConnectSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const parsed = parseShareLink(linkInput)
    if (!parsed) {
      setLinkError('Paste a valid OpenOptimize share link ending in /s/<token>.')
      return
    }
    void connectWithLink(parsed, true)
  }

  const handleDisconnect = async () => {
    await host.clearLinkedBriefUrl()
    activeConnection.current = null
    setActiveLink(null)
    setBriefResponse(null)
    setSnapshot(null)
    setDocError(null)
    setLoadingBrief(false)
    setConflict(null)
    setOpenView(null)
    setSyncState({ kind: 'idle' })
    setLinkError('')
    metaEdited.current = { title: false, description: false }
    currentMeta.current = NO_META
    setMeta(NO_META)
  }

  const handleMetaChange = (next: PageMeta) => {
    const prev = currentMeta.current
    metaEdited.current = {
      title: metaEdited.current.title || next.title !== prev.title,
      description: metaEdited.current.description || next.description !== prev.description,
    }
    currentMeta.current = next
    setMeta(next)
    // The fields are saved only by Sync, so a change since the last one is not synced yet.
    setSyncState((state) => (state.kind === 'saved' ? { kind: 'idle' } : state))
  }

  const handleInsertHeading = async (level: 2 | 3, text: string) => {
    await host.insertHeading(level, text)
    await refreshDoc()
  }

  const openConflictFromServer = async (connection: Connection) => {
    try {
      const latest = await fetchSharedBrief(connection.link)
      if (activeConnection.current !== connection) return
      applySharedBrief(connection, latest, true)
    } catch (err) {
      if (activeConnection.current !== connection) return
      setConflict({
        serverDraft: null,
        fetchError: err instanceof Error ? err.message : 'Could not load the newer draft.',
      })
    }
  }

  const performSync = async (mode: 'sync' | 'overwrite') => {
    const connection = activeConnection.current
    if (!connection?.docId || connection.saving || !briefResponse?.can_edit) return
    const targetRevision = mode === 'overwrite' ? conflict?.serverDraft?.revision : connection.syncedRevision
    if (targetRevision === undefined || (mode === 'sync' && conflict !== null)) return

    connection.saving = true
    setSyncState({ kind: 'saving' })

    try {
      // The save needs its own read so it includes edits made since the last poll.
      let freshSnapshot: DocSnapshot
      try {
        freshSnapshot = await readDocument(connection)
      } catch (err) {
        if (activeConnection.current === connection) {
          setSyncState({ kind: 'error', message: readFailureMessage(err) })
        }
        return
      }
      if (activeConnection.current !== connection) return

      const doc = snapshotToDoc(freshSnapshot, { includeImages: false })
      const sentMeta = currentMeta.current
      const saved = await syncSharedDraft(connection.link, doc, targetRevision, sentMeta)
      // Remember the save even if the sidebar closed or changed link meanwhile: it is keyed by Doc
      // and link, and forgetting it would later report the writer's own save as someone else's.
      let remembered = true
      try {
        await host.rememberDraftRevision(connection.docId, connection.link.canonicalUrl, saved.revision, true)
      } catch {
        remembered = false
      }
      if (activeConnection.current !== connection) return

      connection.syncedRevision = saved.revision
      connection.latestRevision = Math.max(connection.latestRevision, saved.revision)
      setConflict((prev) => prev?.serverDraft && prev.serverDraft.revision > saved.revision ? prev : null)
      setOpenView((prev) => (prev === 'server-draft' ? null : prev))
      // Saved as written, so later changes in OpenOptimize can show here again.
      metaEdited.current = {
        title: metaEdited.current.title && currentMeta.current.title !== sentMeta.title,
        description: metaEdited.current.description && currentMeta.current.description !== sentMeta.description,
      }
      if (!remembered) {
        setSyncState({ kind: 'error', message: 'Draft synced, but this sidebar could not remember its revision.' })
        return
      }
      setSyncState({
        kind: 'saved',
        score: saved.score,
        // Older installs do not send the weights; the brief the sidebar has is the next best.
        weights: saved.weights ?? briefResponse?.data?.weights,
        imagesLeft: freshSnapshot.imageCount,
      })
    } catch (err) {
      if (activeConnection.current !== connection) return
      if (err instanceof AddonApiError && err.status === 409) {
        await openConflictFromServer(connection)
        if (activeConnection.current === connection) setSyncState({ kind: 'idle' })
        return
      }
      setSyncState({
        kind: 'error',
        message: err instanceof Error ? err.message : 'Could not save this draft.',
      })
    } finally {
      connection.saving = false
    }
  }

  const brief = briefResponse?.status === 'ready' ? briefResponse.data : null
  const result = useMemo(() => {
    if (!snapshot || !brief) return null
    return score(brief, blocksFromDoc(snapshotToDoc(snapshot, { includeImages: true })), meta)
  }, [snapshot, brief, meta])
  const outline = useMemo(() => (brief ? outlineOf(brief) : null), [brief])

  const terms = useMemo<ScoredTerm[]>(() => {
    if (!brief || !result) return []
    const byId = new Map(result.terms.map((t) => [t.id, t]))
    return brief.terms.flatMap((t) => {
      const r = byId.get(t.id)
      return r ? [{ ...t, ...r }] : []
    })
  }, [brief, result])

  if (booting) {
    return (
      <div className="flex h-full items-center justify-center p-4 text-(--muted-foreground)">
        Loading…
      </div>
    )
  }

  if (!activeLink || !briefResponse) {
    return (
      <div className="flex h-full flex-col p-3.5">
        <header className="flex items-center gap-2 pb-3 border-b">
          <BrandMark />
          <span className="font-semibold text-[13.5px]">OpenOptimize</span>
          <button
            type="button"
            className="oo-icon-btn ml-auto"
            aria-label={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
            onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
          >
            {theme === 'light' ? <Moon className="size-3.5" /> : <Sun className="size-3.5" />}
          </button>
        </header>

        <form className="mt-4 space-y-3" onSubmit={handleConnectSubmit}>
          <div>
            <h1 className="text-[14px] font-semibold">Link a brief to this Doc</h1>
            <p className="mt-1 text-[12px] text-(--muted-foreground)">
              Paste a share link from your OpenOptimize install. Works for self-hosted and cloud workspaces.
            </p>
          </div>
          <label className="block">
            <span className="sr-only">Share link URL</span>
            <input
              type="url"
              value={linkInput}
              onChange={(e) => setLinkInput(e.target.value)}
              placeholder="https://briefs.example.com/s/..."
              className="w-full rounded-lg border bg-(--panel) px-2.5 py-2 text-[12.5px] outline-none focus:border-(--ring)"
            />
          </label>
          {linkError && (
            <p className="text-[12px] text-(--over)" role="alert">
              {linkError}
            </p>
          )}
          <button type="submit" className="oo-btn oo-btn-primary w-full" disabled={loadingBrief}>
            {loadingBrief ? 'Connecting…' : 'Connect brief'}
          </button>
        </form>

        <p className="mt-auto pt-4 text-[11.5px] text-(--muted-foreground) border-t">
          Scoring runs locally in your browser. Your document is only sent to OpenOptimize if you click Sync.
        </p>
      </div>
    )
  }

  if (briefResponse.status !== 'ready' || !brief) {
    return (
      <div className="flex h-full flex-col p-3.5">
        <header className="flex items-center gap-2 pb-3 border-b">
          <BrandMark />
          <span className="min-w-0 flex-1 truncate font-semibold">{briefResponse.keyword}</span>
          <button
            type="button"
            className="oo-icon-btn"
            aria-label="Disconnect brief"
            onClick={() => void handleDisconnect()}
          >
            <Unlink className="size-3.5" />
          </button>
        </header>
        <div className="mt-4 space-y-3">
          <p className="text-[12.5px] text-(--muted-foreground)">
            This brief is currently <strong className="text-(--foreground)">{briefResponse.status}</strong> and is not
            ready to score yet.
          </p>
          <button
            type="button"
            className="oo-btn w-full"
            disabled={loadingBrief}
            onClick={() => void reloadBrief()}
          >
            <RefreshCw className="size-3.5" />
            {loadingBrief ? 'Refreshing…' : 'Check again'}
          </button>
          {syncState.kind === 'error' && (
            <p className="text-[12px] text-(--over)" role="alert">{syncState.message}</p>
          )}
        </div>
      </div>
    )
  }

  const openTerm = terms.find((t) => t.id === openView)
  const target = briefResponse.target
  const met = (result?.score ?? 0) >= target
  const coveredCount = terms.filter((t) => t.status === 'ok' || t.status === 'over').length

  const questionCount = outline ? outline.searched.length + outline.asked.length : 0
  const headingCount = outline ? outline.pages.reduce((n, p) => n + p.headings.length, 0) : 0
  const plural = (n: number, word: string) => `${n} ${n === 1 ? word : `${word}s`}`

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex h-11 flex-none items-center gap-1.5 border-b px-2.5">
        <BrandMark />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[12.5px] font-semibold leading-tight" title={briefResponse.keyword}>
            {briefResponse.keyword}
          </div>
          <div className="truncate text-[11px] text-(--muted-foreground) leading-tight">
            {snapshot?.articleTab ? `Scoring the “${snapshot.articleTab}” tab` : activeLink.host}
          </div>
        </div>
        <button
          type="button"
          className="oo-icon-btn"
          aria-label="Refresh brief and Doc"
          title="Refresh brief and Doc"
          disabled={loadingBrief}
          onClick={() => void reloadBrief()}
        >
          <RefreshCw className={`size-3.5 ${loadingBrief ? 'animate-spin' : ''}`} />
        </button>
        <button
          type="button"
          className="oo-icon-btn"
          aria-label={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
          title={theme === 'light' ? 'Dark theme' : 'Light theme'}
          onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
        >
          {theme === 'light' ? <Moon className="size-3.5" /> : <Sun className="size-3.5" />}
        </button>
        <button
          type="button"
          className="oo-icon-btn"
          aria-label="Change share link"
          title="Change share link"
          onClick={() => void handleDisconnect()}
        >
          <Unlink className="size-3.5" />
        </button>
      </header>

      {openView ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex h-10 flex-none items-center gap-2 border-b px-2.5">
            <button
              type="button"
              onClick={() => setOpenView(null)}
              aria-label="Back"
              className="oo-icon-btn border"
            >
              <ArrowLeft className="size-3.5" />
            </button>
            <span className="font-semibold text-[12.5px]">
              {openTerm
                ? 'Why this term'
                : openView === 'outline'
                  ? 'Outline'
                  : openView === 'server-draft'
                    ? 'OpenOptimize draft'
                    : openView === 'meta'
                      ? 'SEO title and description'
                      : 'How the score adds up'}
            </span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-3">
            {openTerm ? (
              <TermEvidence brief={brief} term={openTerm} />
            ) : openView === 'outline' ? (
              <OutlinePanel brief={brief} onInsertHeading={handleInsertHeading} />
            ) : openView === 'meta' ? (
              <MetaPanel brief={brief} meta={meta} editable={briefResponse.can_edit} onChange={handleMetaChange} />
            ) : openView === 'server-draft' && conflict?.serverDraft ? (
              <ServerDraftPanel draft={conflict.serverDraft} weights={brief.weights} openUrl={activeLink.canonicalUrl} />
            ) : (
              result && <ScoreEvidence brief={brief} result={result} target={target} />
            )}
          </div>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {!result ? (
            <div className="grid flex-1 place-items-center px-4 text-center text-(--muted-foreground)">
              {docError ?? 'Scoring…'}
            </div>
          ) : (
            <>
              <WriterBrief doc={briefResponse.writer_brief?.doc} />
              <button
                type="button"
                onClick={() => setOpenView('score')}
                className="m-2 flex-none rounded-[10px] bg-(--muted) p-3 text-left hover:bg-(--accent)"
              >
                <div className="flex items-end gap-2.5">
                  <span
                    className="text-[36px] font-bold leading-[0.88] tracking-[-0.04em] tabular-nums"
                    aria-label={`Score ${result.score} of 100`}
                  >
                    {result.score}
                  </span>
                  <span className="text-[11.5px] leading-tight text-(--muted-foreground)">
                    of 100
                    <br />
                    {met ? 'Target reached' : `${target - result.score} to reach ${target}`}
                  </span>
                  <span className="ml-auto rounded-full border px-2 py-0.5 text-[11px] font-medium text-(--muted-foreground)">
                    Explain
                  </span>
                </div>
                <div className="relative mt-3 h-2 rounded-full bg-(--track)">
                  <div
                    className="h-full rounded-full transition-[width] duration-200"
                    style={{
                      width: `${result.score}%`,
                      background: met ? 'var(--good)' : 'var(--foreground)',
                    }}
                  />
                  <div
                    className="absolute -top-1 h-4 w-[3px] rounded-full bg-(--brand)"
                    style={{ left: `calc(${target}% - 1.5px)` }}
                  />
                </div>
                <div className="mt-2.5 grid grid-cols-3 gap-1 text-[11.5px]">
                  {(
                    [
                      ['Coverage', result.coverage],
                      ['Usage', result.usage],
                      ['Structure', result.structure],
                    ] as const
                  ).map(([k, v]) => (
                    <div key={k} className="truncate">
                      <span className="text-(--muted-foreground)">{k}</span>{' '}
                      <span className="font-semibold tabular-nums">{pct(v)}</span>
                    </div>
                  ))}
                </div>
              </button>

              {isCustomWeights(result.weights) && (
                <div className="mx-2 mb-1 flex flex-none items-center px-2.5 py-0.5">
                  <CustomWeightsTag weights={result.weights} />
                </div>
              )}

              {outline && (
                <button
                  type="button"
                  onClick={() => setOpenView('outline')}
                  className="mx-2 flex h-8 flex-none items-center gap-1.5 rounded-lg px-2.5 text-left hover:bg-(--muted)"
                >
                  <span className="font-medium text-[12px]">Outline</span>
                  <span className="min-w-0 flex-1 truncate text-[11.5px] text-(--muted-foreground)">
                    {plural(questionCount, 'question')} ·{' '}
                    {outline.kept ? plural(headingCount, 'heading') : 'no headings'}
                  </span>
                  <span className="rounded-full border px-2 py-0.5 text-[11px] text-(--muted-foreground)">View</span>
                </button>
              )}

              <button
                type="button"
                aria-label="SEO title and description"
                onClick={() => setOpenView('meta')}
                className="mx-2 flex h-8 flex-none items-center gap-1.5 rounded-lg px-2.5 text-left hover:bg-(--muted)"
              >
                <span className="font-medium text-[12px]">SEO title</span>
                <span className="min-w-0 flex-1 truncate text-[11.5px] text-(--muted-foreground)">
                  {metaSummary(meta)}
                </span>
                <span className="rounded-full border px-2 py-0.5 text-[11px] text-(--muted-foreground)">
                  {briefResponse.can_edit ? 'Edit' : 'View'}
                </span>
              </button>

              {result.actions.length > 0 && (
                <div className="flex-none px-3 pt-1.5 pb-2">
                  <h2 className="text-[11.5px] font-medium text-(--muted-foreground)">Do next</h2>
                  <ul className="mt-1 space-y-0.5">
                    {result.actions.slice(0, 3).map((a) => (
                      <li key={a.id}>
                        <button
                          type="button"
                          onClick={() => setOpenView(a.termId ?? 'score')}
                          title={a.detail}
                          className="-mx-1.5 flex h-7 w-[calc(100%+0.75rem)] items-center gap-2 rounded-md px-1.5 text-left hover:bg-(--muted)"
                        >
                          <span className="min-w-0 flex-1 truncate text-[12px] font-medium">{a.text}</span>
                          <span className="rounded-full bg-(--ok-bg) px-1.5 py-px text-[11px] font-semibold tabular-nums text-(--ok-fg)">
                            {pts(a.gain)}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="flex flex-none items-center border-t px-3 py-2">
                <div className="oo-seg">
                  <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>
                    All
                  </button>
                  <button type="button" aria-pressed={filter === 'todo'} onClick={() => setFilter('todo')}>
                    To do
                  </button>
                </div>
                <span className="ml-auto text-[11.5px] tabular-nums text-(--muted-foreground)">
                  {coveredCount} of {terms.length} covered
                </span>
              </div>

              <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-4">
                {tiers.map((tier) => {
                  const all = terms.filter((t) => t.tier === tier)
                  const list = filter === 'todo' ? all.filter((t) => t.status !== 'ok') : all
                  if (all.length === 0) return null
                  return (
                    <section key={tier} className="mt-2.5">
                      <h3 className="flex items-baseline justify-between text-[11.5px] font-medium">
                        {tierLabel[tier]}
                        <span className="font-normal tabular-nums text-(--muted-foreground)">
                          {all.filter((t) => t.status === 'ok' || t.status === 'over').length} of {all.length}
                        </span>
                      </h3>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {list.map((t) => (
                          <button
                            key={t.id}
                            type="button"
                            className="oo-tag"
                            data-status={t.status}
                            title={termHint(t)}
                            aria-label={`${t.term}. ${termHint(t)}`}
                            onClick={() => setOpenView(t.id)}
                          >
                            <span className="truncate">{t.term}</span>
                            <b>
                              {t.count}/{rangeText(t)}
                            </b>
                          </button>
                        ))}
                        {list.length === 0 && (
                          <span className="text-[11.5px] text-(--muted-foreground)">All in range.</span>
                        )}
                      </div>
                    </section>
                  )
                })}
              </div>
            </>
          )}
        </div>
      )}

      <footer className="flex-none border-t bg-(--panel) p-2.5">
        {briefResponse.can_edit ? (
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                className="oo-btn oo-btn-primary flex-1"
                disabled={syncState.kind === 'saving' || !snapshot || conflict !== null}
                onClick={() => void performSync('sync')}
              >
                {syncState.kind === 'saving' ? 'Syncing…' : 'Sync to OpenOptimize'}
              </button>
              <button
                type="button"
                className="oo-icon-btn border"
                aria-label="Re-read Google Doc"
                title="Re-read Google Doc"
                onClick={() => void refreshDoc()}
              >
                <RefreshCw className="size-3.5" />
              </button>
            </div>
            {syncState.kind === 'saved' && (
              <p className="text-[11.5px] text-(--good)" role="status">
                Synced{syncState.score !== null ? ` · Score ${syncState.score}` : ''}
                {syncState.imagesLeft > 0
                  ? ` · ${syncState.imagesLeft} ${syncState.imagesLeft === 1 ? 'image stays' : 'images stay'} in Google Docs`
                  : ''}
                {syncState.score !== null && (
                  <CustomWeightsTag weights={syncState.weights} className="ml-1.5 align-middle" />
                )}
              </p>
            )}
            {syncState.kind === 'error' && (
              <p className="text-[11.5px] text-(--over)" role="alert">
                {syncState.message}
              </p>
            )}
            {conflict && (
              <div className="space-y-2 rounded-lg border border-(--over) bg-(--muted) p-2.5" role="alert">
                <div className="space-y-1">
                  {conflict.firstConnection ? (
                    <>
                      <p className="text-[12px] font-semibold text-(--over)">OpenOptimize already has a draft</p>
                      <p className="text-[11.5px] leading-snug text-(--foreground)">
                        This Doc has not synced with this brief before. Check the draft in OpenOptimize before you
                        replace it.
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-[12px] font-semibold text-(--over)">OpenOptimize has a newer draft</p>
                      <p className="text-[11.5px] leading-snug text-(--foreground)">
                        Someone saved this draft in OpenOptimize since you loaded or last synced it, so this Doc was
                        not saved.
                      </p>
                    </>
                  )}
                  {conflict.serverDraft ? (
                    <p className="text-[11px] text-(--muted-foreground)">
                      Saved in OpenOptimize · {plural(conflict.serverDraft.words, 'word')}
                      {conflict.serverDraft.score !== null ? ` · Score ${conflict.serverDraft.score}` : ''}
                      {conflict.serverDraft.updated && shortDateTime(conflict.serverDraft.updated)
                        ? ` · ${shortDateTime(conflict.serverDraft.updated)}`
                        : ''}
                      {conflict.serverDraft.score !== null && (
                        <CustomWeightsTag weights={brief.weights} className="ml-1.5 align-middle" />
                      )}
                    </p>
                  ) : conflict.fetchError ? (
                    <p className="text-[11px] text-(--over)">
                      Could not load the newer draft ({conflict.fetchError}). Press Reload brief to try again.
                    </p>
                  ) : null}
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px]">
                  {conflict.serverDraft && (
                    <button
                      type="button"
                      className="font-medium underline underline-offset-2 hover:text-(--brand)"
                      onClick={() => setOpenView('server-draft')}
                    >
                      View newer draft
                    </button>
                  )}
                  <a
                    href={activeLink.canonicalUrl}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 font-medium underline underline-offset-2 hover:text-(--brand)"
                  >
                    Open in OpenOptimize
                    <ExternalLink className="size-3" aria-hidden="true" />
                  </a>
                </div>
                <p className="text-[11px] leading-snug text-(--muted-foreground)">
                  <strong>Reload brief</strong> refreshes the brief and newer draft without changing this Doc.{' '}
                  <strong>Overwrite with this Doc</strong> replaces the OpenOptimize draft with your Google Doc.
                </p>
                <div className="flex flex-col gap-1.5">
                  <button
                    type="button"
                    className="oo-btn w-full h-7! text-[11.5px]!"
                    disabled={loadingBrief || syncState.kind === 'saving'}
                    onClick={() => void reloadBrief()}
                  >
                    {loadingBrief ? 'Reloading…' : 'Reload brief'}
                  </button>
                  <button
                    type="button"
                    className="oo-btn w-full h-7! text-[11.5px]!"
                    disabled={syncState.kind === 'saving' || loadingBrief || !conflict.serverDraft}
                    onClick={() => void performSync('overwrite')}
                  >
                    Overwrite with this Doc
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="flex items-center justify-between text-[11.5px] text-(--muted-foreground)">
            <span>View-only link — live score only</span>
            <button
              type="button"
              className="oo-icon-btn"
              aria-label="Re-read Google Doc"
              title="Re-read Google Doc"
              onClick={() => void refreshDoc()}
            >
              <RefreshCw className="size-3.5" />
            </button>
          </div>
        )}
      </footer>
    </div>
  )
}

export function App({ host: suppliedHost }: { host?: HostBridge } = {}) {
  const host = useMemo(() => suppliedHost ?? createHostBridge(), [suppliedHost])
  const [previewText, setPreviewState] = useState(() => (host.isAppsScript ? '' : getPreviewText()))

  useEffect(() => {
    if (host.isAppsScript || suppliedHost) return
    const syncPreview = () => setPreviewState(getPreviewText())
    window.addEventListener(PREVIEW_CHANGE_EVENT, syncPreview)
    return () => window.removeEventListener(PREVIEW_CHANGE_EVENT, syncPreview)
  }, [host.isAppsScript, suppliedHost])

  if (host.isAppsScript || suppliedHost) {
    return <Sidebar host={host} />
  }

  // Local dev workbench: shows a mock Doc beside the exact 300 px Google Docs sidebar width.
  return (
    <div className="flex h-full bg-(--background)">
      <div className="flex min-w-0 flex-1 flex-col p-6">
        <div className="mx-auto flex h-full w-full max-w-2xl flex-col rounded-xl border bg-(--panel) p-5">
          <div className="mb-3 flex items-center justify-between border-b pb-2">
            <div>
              <h1 className="font-semibold text-[14px]">Google Docs local preview</h1>
              <p className="text-[12px] text-(--muted-foreground)">
                Edit markdown headings (# / ##), paragraphs and bullet lists (- ) to watch the 300 px sidebar update.
              </p>
            </div>
          </div>
          <textarea
            aria-label="Simulated Google Doc content"
            value={previewText}
            onChange={(e) => {
              setPreviewState(e.target.value)
              setPreviewText(e.target.value)
            }}
            className="min-h-0 flex-1 resize-none bg-transparent font-mono text-[13px] leading-relaxed outline-none"
          />
        </div>
      </div>
      <aside className="h-full w-[300px] flex-none border-l bg-(--panel)">
        <Sidebar host={host} />
      </aside>
    </div>
  )
}
