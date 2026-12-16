import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Brief } from '@openoptimize/scorer'
import type { JSONContent } from '@tiptap/react'
import { Download, FileText, Moon, PanelRight, ScanText, Search, Sun } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { copyRich } from '@/lib/clipboard'
import { loadPicture, toDocx } from '@/lib/docx'
import { download, draftExports, fileName } from '@/lib/export'
import { shortDate } from '@/lib/format'
import { useLook } from '@/lib/look'
import { useNarrow, useTitle } from '@/lib/page'
import { setTerms, showTerm } from '@/lib/terms'
import type { DraftState, Saved, WriterBrief as WriterBriefState } from '@/lib/types'
import { moveBriefTable } from '@/lib/writer-brief'
import type { Node as PMNode } from '@tiptap/pm/model'
import { useScore } from '@/score/useScore'
import { BriefPanel, type PagesControl, type TermsControl } from './BriefPanel'
import { Draft, Toolbar, useDraft, useWriterBriefEditor } from './Editor'
import { useWriterBriefOpen, WriterBrief } from './WriterBrief'
import { FindBar } from './FindBar'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'

type SaveState = 'saved' | 'unsaved' | 'saving' | 'failed' | 'conflict'
const saveText: Record<SaveState, string> = { saved: 'Saved', unsaved: 'Saving…', saving: 'Saving…', failed: 'Not saved. Trying again…', conflict: 'Changed somewhere else' }
const SAVE_AFTER = 1200
const RETRY_AFTER = 5000

/** Saves a little after typing stops. A stale tab is told to reload instead of overwriting newer work. */
function useAutosave(initialRevision: number, save: (doc: JSONContent, revision: number) => Promise<{ revision: number }>) {
  const [state, setState] = useState<SaveState>('saved')
  const revision = useRef(initialRevision)
  const latest = useRef<JSONContent | null>(null)
  const dirty = useRef(false)
  const running = useRef(false)
  const timer = useRef<number | undefined>(undefined)
  const saveRef = useRef(save)
  saveRef.current = save

  const flush = useCallback(async () => {
    if (running.current || !dirty.current || !latest.current) return
    running.current = true
    dirty.current = false
    setState('saving')
    try {
      const saved = await saveRef.current(latest.current, revision.current)
      revision.current = saved.revision
      running.current = false
      if (dirty.current) void flush()
      else setState('saved')
    } catch (e) {
      running.current = false
      if (e instanceof ApiError && e.status === 409) {
        setState('conflict')
        return
      }
      dirty.current = true
      setState('failed')
      timer.current = window.setTimeout(() => void flush(), RETRY_AFTER)
    }
  }, [])

  const changed = useCallback((doc: JSONContent) => {
    latest.current = doc
    dirty.current = true
    setState((s) => (s === 'conflict' ? s : 'unsaved'))
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void flush(), SAVE_AFTER)
  }, [flush])

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty.current || running.current) e.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      window.clearTimeout(timer.current)
      // Leaving the screen: send what is unsaved now rather than lose it.
      void flush()
    }
  }, [flush])

  return { state, changed }
}

/** The writer's brief as the screen has it: the saved copy, whether this person may change it, and how to save it. */
export type WriterBriefControl = WriterBriefState & { canEdit: boolean; save: (doc: JSONContent, revision: number) => Promise<{ revision: number }> }

const noSave = async () => ({ revision: 0 })

export function Workbench({ brief, keyword, target, draft, canEdit, save, upload, crumb, actions, footer, pages, edit, writerBrief }: {
  brief: Brief
  keyword: string
  target: number
  draft: DraftState
  canEdit: boolean
  save: (doc: JSONContent, revision: number) => Promise<Saved>
  /** Set where images can be uploaded: sends a file and gives back its address, and the largest file taken. */
  upload?: { send: (file: File) => Promise<string>; maxBytes: number }
  crumb?: ReactNode
  actions?: ReactNode
  footer?: ReactNode
  /** Set for the brief's owner: lets them change which pages the brief reads. */
  pages?: PagesControl
  /** Set for the brief's owner: lets them leave terms out and add their own. */
  edit?: TermsControl
  /** Instructions for the writer, shown beside the draft. Never scored, never exported. */
  writerBrief?: WriterBriefControl
}) {
  const [doc, setDoc] = useState<JSONContent>(draft.doc)
  const [panel, setPanel] = useState(true)
  // Under 1024px there is no room for the brief beside the page: it slides over it instead, and starts closed.
  const narrow = useNarrow(1024)
  const [drawer, setDrawer] = useState(false)
  const shown = narrow ? drawer : panel
  const show = (on: boolean) => (narrow ? setDrawer(on) : setPanel(on))
  const opener = useRef<HTMLButtonElement>(null)
  const closer = useRef<HTMLButtonElement>(null)
  const closeDrawer = () => {
    setDrawer(false)
    // Back to where the person was, once the button that opens it is on the page again.
    requestAnimationFrame(() => opener.current?.focus())
  }
  useEffect(() => {
    if (narrow && drawer) closer.current?.focus()
  }, [narrow, drawer])
  useTitle(keyword)
  const [finding, setFinding] = useState(false)
  const [look, setLook] = useLook()
  const [exported, setExported] = useState<'copied' | 'word' | 'failed' | null>(null)
  // Every export reads the draft's own editor. The writer's brief is a separate editor, so it is never in one.
  const exports = () => (editor ? draftExports(editor, window.location.origin) : null)
  const copyDraft = async () => {
    const out = exports()
    if (!out) return
    const ok = await copyRich(out.html, out.text)
    setExported(ok ? 'copied' : 'failed')
    window.setTimeout(() => setExported(null), 2500)
  }
  const downloadWord = async () => {
    setExported('word')
    try {
      const file = await toDocx(exports()?.json ?? doc, { title: keyword, picture: loadPicture, origin: window.location.origin })
      download(fileName(keyword, 'docx'), file, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
      setExported(null)
    } catch {
      setExported('failed')
      window.setTimeout(() => setExported(null), 2500)
    }
  }
  const autosave = useAutosave(draft.revision, save)
  const onChange = useCallback((next: JSONContent) => { setDoc(next); autosave.changed(next) }, [autosave])
  const [imageError, setImageError] = useState<string | null>(null)
  const uploads = useMemo(() => (canEdit && upload ? { ...upload, onError: setImageError } : null), [canEdit, upload])
  const writerSave = useAutosave(writerBrief?.revision ?? 0, writerBrief?.save ?? noSave)
  const writerChanged = writerSave.changed
  const canEditBrief = Boolean(writerBrief?.canEdit)
  const writer = useWriterBriefEditor({ doc: writerBrief?.doc ?? { type: 'doc', content: [{ type: 'paragraph' }] }, editable: canEditBrief, onChange: writerChanged })
  const [, setWriterOpen] = useWriterBriefOpen()
  // A table headed "Brief" was just pasted into the draft: it stays there until the person says to move it.
  const [briefTable, setBriefTable] = useState<{ pasted: PMNode | null } | null>(null)
  const onBriefTable = useMemo(() => (canEdit && canEditBrief ? (pasted: PMNode | null) => setBriefTable({ pasted }) : undefined), [canEdit, canEditBrief])
  const editor = useDraft({ doc: draft.doc, editable: canEdit, onChange, onFind: () => setFinding(true), uploads, onBriefTable })
  const moveTable = () => {
    // A writer's brief changed somewhere else is read only here, so nothing is moved into it.
    if (editor && writer?.isEditable && briefTable && moveBriefTable(editor, writer, briefTable.pasted)) {
      setWriterOpen(true)
      show(true)
    }
    setBriefTable(null)
  }
  const result = useScore(brief, doc)
  const conflict = autosave.state === 'conflict'
  // Goes to the end so nothing already written moves. The draft keeps its place and its focus.
  const addHeading = useCallback((level: 2 | 3, text: string) => {
    editor?.chain().insertContentAt(editor.state.doc.content.size, { type: 'heading', attrs: { level }, content: [{ type: 'text', text }] }).run()
  }, [editor])

  useEffect(() => {
    if (conflict) editor?.setEditable(false)
  }, [conflict, editor])
  // Same for the writer's brief: a stale copy stops taking changes rather than overwrite newer ones.
  useEffect(() => {
    if (writerSave.state === 'conflict') writer?.setEditable(false)
  }, [writerSave.state, writer])

  // The draft's marks need the brief, each term's state for its colour, and whether all terms are shown.
  const states = useMemo(() => (result ? result.terms.map((t) => t.status) : []), [result])
  const statesKey = states.join()
  useEffect(() => {
    if (editor && !editor.isDestroyed) editor.view.dispatch(setTerms(editor.state.tr, { brief, status: states, all: look.terms }))
    // `states` is a new list with every score; only a change in its contents should redraw the marks.
  }, [editor, brief, statesKey, look.terms])
  const stepTerm = useCallback((id: string | null, step: -1 | 0 | 1) => {
    if (!editor || editor.isDestroyed) return { at: 0, of: 0 }
    const term = id === null ? -1 : brief.terms.findIndex((t) => t.id === id)
    return showTerm(editor.view, term < 0 ? null : term, step)
  }, [editor, brief])

  return (
    <div className="flex h-full gap-2">
      <div className="card page flex min-w-0 flex-1 flex-col overflow-hidden">
        <div className="flex h-12 flex-none items-center gap-2 border-b px-4">
          <FileText className="size-4 flex-none text-muted-foreground" />
          {crumb}
          <span className="truncate font-medium">{keyword}</span>
          <span className={`ml-auto flex-none text-[12.5px] ${autosave.state === 'failed' || conflict ? 'text-over' : 'text-muted-foreground'}`} role="status">
            {canEdit ? saveText[autosave.state] : 'View only'}
            {/* On a phone there is room for the save state or the count, and the save state matters more. */}
            <span className="max-sm:hidden"> · {(result?.words ?? draft.words).toLocaleString('en-AU')} of {brief.words.min.toLocaleString('en-AU')}+ words</span>
          </span>
          <Popover>
            <PopoverTrigger render={<button aria-label="Export" title="Export" className="tool flex-none" />}><Download className="size-4" /></PopoverTrigger>
            <PopoverContent align="end" className="w-52 gap-1 p-1.5 text-[13.5px]">
              <button className="nav-item" onClick={copyDraft}>{exported === 'copied' ? 'Copied' : 'Copy draft'}</button>
              <button className="nav-item" onClick={() => { const out = exports(); if (out) download(fileName(keyword, 'md'), out.markdown, 'text/markdown') }}>Download Markdown</button>
              <button className="nav-item" onClick={() => { const out = exports(); if (out) download(fileName(keyword, 'html'), `${out.html}\n`, 'text/html') }}>Download HTML</button>
              <button className="nav-item" disabled={exported === 'word'} onClick={downloadWord}>{exported === 'word' ? 'Making the Word file…' : 'Download Word'}</button>
              {exported === 'failed' && <p className="px-2.5 py-1 text-[12.5px] text-over" role="alert">That did not work. Try again.</p>}
            </PopoverContent>
          </Popover>
          {!shown && <button ref={opener} aria-label="Show brief" title="Show brief" aria-expanded={false} className="tool flex-none" onClick={() => show(true)}><PanelRight className="size-4" /></button>}
        </div>
        {/* A row of its own: the tools need the width, and the keyword and save state stay readable. */}
        <div className="flex h-10 flex-none items-center gap-0.5 overflow-x-auto border-b px-3">
          {canEdit && !conflict && <Toolbar editor={editor} className="gap-0.5" />}
          <button type="button" aria-label="Show the brief's terms in the draft" title="Show the brief's terms in the draft" aria-pressed={look.terms} className="tool ml-auto flex-none" onClick={() => setLook({ ...look, terms: !look.terms })}><ScanText className="size-4" /></button>
          <button type="button" aria-label="Find and replace" title="Find and replace" aria-pressed={finding} className="tool flex-none" onClick={() => setFinding(!finding)}><Search className="size-4" /></button>
          {/* The page's own light or dark, apart from the app's theme: it is the writing surface that matters here. */}
          <button type="button" aria-label={look.page === 'white' ? 'Dark page' : 'Light page'} title={look.page === 'white' ? 'Dark page' : 'Light page'} className="tool flex-none" onClick={() => setLook({ ...look, page: look.page === 'white' ? 'dark' : 'white' })}>
            {look.page === 'white' ? <Moon className="size-4" /> : <Sun className="size-4" />}
          </button>
        </div>
        {finding && editor && <FindBar editor={editor} canReplace={canEdit && !conflict} onClose={() => setFinding(false)} />}
        {conflict && (
          <div className="flex flex-none items-center gap-3 bg-(--over-bg) px-4 py-2.5 text-(--over-fg)" role="alert">
            This draft was changed somewhere else, so this copy is now read only.
            <button className="btn ml-auto bg-(--page-bg) text-foreground" onClick={() => window.location.reload()}>Reload the latest</button>
          </div>
        )}
        {briefTable && !conflict && (
          <div className="flex flex-none flex-wrap items-center gap-x-3 gap-y-2 bg-muted px-4 py-2.5" role="status">
            {/* On a phone the question takes a line of its own and the buttons sit under it. */}
            <span className="min-w-0 basis-full sm:flex-1 sm:basis-0">This paste starts with a brief table. Move it to the writer’s brief, where it is not scored or exported?</span>
            <span className="ml-auto flex flex-none gap-2">
              <button className="btn bg-(--page-bg)" onClick={() => setBriefTable(null)}>Keep in draft</button>
              <button className="flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90" onClick={moveTable}>Move to writer’s brief</button>
            </span>
          </div>
        )}
        {imageError && (
          <div className="flex flex-none items-center gap-3 bg-(--over-bg) px-4 py-2.5 text-(--over-fg)" role="alert">
            {imageError}
            <button className="btn ml-auto bg-(--page-bg) text-foreground" onClick={() => setImageError(null)}>Dismiss</button>
          </div>
        )}
        <div className="min-h-0 flex-1 overflow-y-auto px-10 pt-12 max-md:px-5 max-md:pt-8"><Draft editor={editor} /></div>
      </div>

      {shown && narrow && <div className="fixed inset-0 z-30 bg-black/50" onClick={closeDrawer} aria-hidden="true" />}
      {shown && (
        <aside
          aria-label="Brief"
          onKeyDown={narrow ? (e) => { if (e.key === 'Escape' && !e.defaultPrevented) closeDrawer() } : undefined}
          className={narrow ? 'fixed inset-y-0 right-0 z-40 flex w-[min(384px,100vw)] flex-col gap-2 bg-background p-2 shadow-2xl' : 'flex w-[368px] flex-none flex-col gap-2'}
        >
          <div className="flex h-12 flex-none items-center gap-1 px-1">
            <span className="font-semibold">Brief</span>
            <span className="ml-2 rounded-full border px-2 text-[11.5px] leading-5 text-muted-foreground" title={`Built by builder ${brief.builder}`}>{shortDate(brief.fetchedAt)}</span>
            <button ref={closer} aria-label="Hide brief" title="Hide brief" onClick={() => (narrow ? closeDrawer() : setPanel(false))} className="ml-auto grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"><PanelRight className="size-[18px]" /></button>
            {actions}
          </div>
          {writerBrief && <WriterBrief editor={writer} canEdit={canEditBrief} saving={saveText[writerSave.state]} />}
          <BriefPanel brief={brief} result={result} target={target} footer={footer} pages={pages} edit={edit} addHeading={canEdit && !conflict ? addHeading : undefined} showTerm={stepTerm} />
        </aside>
      )}
    </div>
  )
}

/** What the editor's place shows while a brief is still being built, or could not be. */
export function BuildState({ keyword, status, progress, error, children }: { keyword: string; status: string; progress: string; error: string; children?: ReactNode }) {
  const failed = status === 'failed'
  useTitle(keyword)
  return (
    <div className="card grid h-full place-items-center overflow-y-auto p-8">
      <div className="w-full max-w-[460px] text-center">
        <h1 className="text-[20px] font-bold tracking-[-0.02em]">{keyword}</h1>
        {failed ? (
          <>
            <p role="alert" className="mt-3 rounded-[10px] bg-(--over-bg) px-3.5 py-2.5 text-(--over-fg)">{error || 'Something went wrong building this brief.'}</p>
            <div className="mt-5 flex justify-center gap-2">{children}</div>
          </>
        ) : (
          <>
            <p className="mt-2 text-muted-foreground">Building the brief from the pages that rank. This takes about two minutes, and you can leave this screen.</p>
            <div className="mx-auto mt-6 h-1.5 w-56 overflow-hidden rounded-full bg-track"><div className="h-full w-1/3 animate-[slide_1.4s_ease-in-out_infinite] rounded-full bg-(--brand)" /></div>
            <p className="mt-4 font-medium" role="status">{progress || 'Waiting to start'}…</p>
          </>
        )}
      </div>
    </div>
  )
}
