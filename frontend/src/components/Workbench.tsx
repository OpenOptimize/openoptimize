import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { AiWeights, Brief, PageMeta } from '@openoptimize/scorer'
import type { Editor, JSONContent } from '@tiptap/react'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { useBlocker } from 'react-router'
import { Download, FileText, History as HistoryIcon, Maximize2, Minimize2, Moon, PanelRight, ScanText, Search, Sun } from 'lucide-react'
import { copyRich } from '@/lib/clipboard'
import { loadPicture, toDocx } from '@/lib/docx'
import { download, draftExports, fileName, pageOf, propertyFields } from '@/lib/export'
import { keptAddresses, unknownImages, type ImageAddresses } from '@/lib/image-address'
import { useWriting } from '@/lib/writing'
import { FOCUS_KEYS, focusMessage, isFocusShortcut, useFocusFrame, useFocusMode } from '@/lib/focus'
import { useLook } from '@/lib/look'
import { MENU_OPENED, useNarrow, useTitle } from '@/lib/page'
import { setTerms, showTerm } from '@/lib/terms'
import type { AiPage, DraftBody, DraftState, Restored, RestorePart, Saved, UnsavedKept, VersionFull, WriterBrief as WriterBriefState } from '@/lib/types'
import { Autosave, type Save, type SaveState } from '@/lib/autosave'
import { uploadsPending } from '@/lib/image'
import { WORKSPACE_MOVED } from '@/lib/api'
import { asLines, forgetOwn, forgetWriting, keepWriting, keptText, keptWriting, newOpening, type KeptWriting } from '@/lib/kept-writing'
import { beforeSignOut } from '@/lib/before-sign-out'
import { useSignedIn } from '@/lib/session'
import { isBlank, keepBriefTable, moveBriefTable } from '@/lib/writer-brief'
import { carryRead, readRevision } from '@/lib/brief-read'
import { useScore } from '@/score/useScore'
import { briefFileName, briefMarkdown } from '@/lib/brief-markdown'
import { BriefExportContext, BriefMore, type MakeBrief } from './BriefExport'
import { BriefPanel, type PagesControl, type TermsControl } from './BriefPanel'
import { SendButton, SendDialog, SendNote } from './Send'
import { WordPressSection } from './WordPressSection'
import { useSend } from '@/lib/sending'
import { useLinks, type LinksSource, type SiteChoice } from '@/lib/links'
import { DoneButton, DoneNote, useDone, type DoneControl } from './Done'
import { useAiCheck, useFactChoices, useIgnoredFacts, type ChooseFacts, type IgnoreFacts } from './AiScore'
import { aiInputOf, choicesOf, outOfDate } from '@/lib/ai-score'
import { Draft, Toolbar, useDraft, useWriterBriefEditor } from './Editor'
import { FindBar } from './FindBar'
import { HistoryPanel, RestoreDialog, VersionPage, heldOf, useHistory, type HistorySource } from './History'
import { MetaFields, SEO_FIELDS_KEY } from './MetaFields'
import { PropertiesPane } from './PropertiesPane'
import { anySet, propertiesBody, propertiesOf, type Properties } from '@/lib/properties'
import type { PropertiesBody } from '@/lib/types'
import { whenOf, type Held } from '@/lib/history'
import { useRememberedOpen } from '@/lib/remember'
import { savedSlug, unusable } from '@/lib/slug'
import { BringIn } from './BringIn'
import { ImportPageDialog } from './ImportPageDialog'
import { ScoreChip } from './ScoreChip'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'

const SIDE_KEY = 'openoptimize.side-panel'

// Kept by the version before, it has no social fields.
const restoredSocial = (sent: PropertiesBody['social'] | undefined) => ({ socialTitle: sent?.title ?? '', socialDescription: sent?.description ?? '', socialImage: sent?.image.mode === 'chosen' ? sent.image.image : null })
/** What a save sent, as the screen holds it. */
const restored = (sent: PropertiesBody): Properties => ({ excerpt: sent.excerpt, mode: sent.featured.mode, image: sent.featured.image ?? null, alt: sent.featured.alt, ...restoredSocial(sent.social) })

export const saveText: Record<SaveState, string> = { saved: 'Saved', unsaved: 'Saving…', saving: 'Saving…', failed: 'Not saved. Trying again…', conflict: 'Changed somewhere else', refused: 'Not saved' }
export const trouble = (state: SaveState) => state === 'failed' || state === 'conflict' || state === 'refused'

/**
 * The header's save state, for the draft and the writer's brief together: the writer's brief is out
 * of sight when the side panel is hidden, and a problem with it must not read as Saved.
 */
function headerSave(draft: SaveState, writer: SaveState, why = ''): { text: string; alarm: boolean } {
  const what = (state: SaveState) => (state === 'conflict' ? 'changed somewhere else' : 'not saved')
  if (trouble(draft) && trouble(writer)) {
    return { text: what(draft) === what(writer) ? `Draft and instructions ${what(draft)}` : `Draft ${what(draft)}. Instructions ${what(writer)}`, alarm: true }
  }
  // A refusal says why, in the server's words: the same save would be refused again, so it isn't retried.
  if (draft === 'refused') return { text: why ? `Not saved: ${why}` : 'Not saved', alarm: true }
  if (trouble(draft)) return { text: saveText[draft], alarm: true }
  if (writer === 'conflict') return { text: 'Instructions changed somewhere else', alarm: true }
  if (writer === 'failed') return { text: 'Instructions not saved. Trying again…', alarm: true }
  if (writer === 'refused') return { text: 'Instructions not saved', alarm: true }
  return { text: saveText[draft === 'saved' ? writer : draft], alarm: false }
}

/**
 * Saves a little after typing stops. A stale tab is told to reload instead of overwriting newer work.
 * The saver keeps the save it was made with, so it only ever writes to the brief or link it was made
 * for: a screen showing another one is a new Workbench with savers of its own.
 */
export function useAutosave<T>(initialRevision: number, save: Save<T>) {
  const [state, setState] = useState<SaveState>('saved')
  const [saver] = useState(() => new Autosave<T>(initialRevision, save, setState))
  useEffect(() => {
    saver.open()
    const warn = (e: BeforeUnloadEvent) => { if (saver.pending) e.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      saver.dispose()
    }
  }, [saver])
  return { state, reason: saver.reason, changed: saver.changed, saveNow: saver.saveNow, replace: saver.replace, settle: saver.settle, discard: saver.discard, pending: () => saver.pending, losing: () => saver.losing, shut: () => saver.shut, stale: () => saver.state === 'conflict', saved: () => saver.state === 'saved', revision: () => saver.saved }
}

const ALL_PARTS: RestorePart[] = ['text', 'seo_title', 'description', 'slug', 'excerpt', 'featured', 'social', 'facts']
const cannotRestoreStale = 'This draft was changed somewhere else, so nothing was put back. Reload to get the latest.'

const frozen = new PluginKey('frozen')
const importing = new PluginKey('importing')

/**
 * A copy changed somewhere else stops taking changes, from typing or from any tool, rather than
 * show something that will never be saved. Reported without a change: it has nothing more to save.
 */
export function freeze(editor: Editor) {
  editor.setEditable(false, false)
  if (!editor.state.plugins.some((p) => p.spec.key === frozen)) editor.registerPlugin(new Plugin({ key: frozen, filterTransaction: (tr) => !tr.docChanged }))
}

const clashText = (how: 'sending' | 'kept' | 'here' | 'nowhere', inHistory: boolean): string => ({
  sending: 'Keeping what you typed…',
  kept: inHistory ? 'What you typed is in History.' : 'What you typed was kept for the team this brief belongs to.',
  here: 'What you typed is kept in this browser only.',
  nowhere: 'What you typed could not be kept. Copy it before you reload.',
})[how]

/**
 * Moving to another screen inside the app closes this one, and anything unsaved goes with it.
 * What is waiting is sent first; if any of it is not kept, the person is asked before leaving.
 */
export function useSaveBeforeLeaving(savers: { settle: () => Promise<void>; pending: () => boolean; discard: () => void }[], keep: () => Promise<void> = async () => {}) {
  // A last save can be refused as stale too: `keep` sends what it held to be kept (decision 0130) before anyone is asked.
  const lastly = useRef(keep)
  lastly.current = keep
  const settleAll = async () => {
    await Promise.all(savers.map((s) => s.settle()))
    await lastly.current()
  }
  const blocker = useBlocker(({ currentLocation, nextLocation }) => currentLocation.pathname !== nextLocation.pathname && savers.some((s) => s.pending()))
  const leaving = blocker.state === 'blocked'
  const answer = useRef(blocker)
  answer.current = blocker
  useEffect(() => {
    if (!leaving) return
    let gone = false
    void (async () => {
      await settleAll()
      if (gone) return
      const lost = savers.some((s) => s.pending())
      if (!lost) answer.current.proceed?.()
      else if (window.confirm('Some changes here are not saved and will be lost if you leave. Leave anyway?')) {
        // Agreed to lose them: leaving must not send them after all.
        savers.forEach((s) => s.discard())
        answer.current.proceed?.()
      } else answer.current.reset?.()
    })()
    return () => { gone = true }
    // The savers are the same for the life of the screen; only a new attempt to leave asks again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [leaving])
  useEffect(() => beforeSignOut({
    ready: async () => {
      await settleAll()
      return !savers.some((s) => s.pending()) || window.confirm('Some changes here are not saved and will be lost if you sign out. Sign out anyway?')
    },
    // Only once signed out: if that fails, the person is still here, and typing has to go on being saved.
    done: () => savers.forEach((s) => s.discard()),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [])
}

/** The writer's brief as the screen has it: the saved copy, whether this person may change it, how to save it, and the name this browser remembers reading it under. */
export type WriterBriefControl = WriterBriefState & { canEdit: boolean; save: Save; readAs: string }

const copyWriting = (kept: Omit<KeptWriting, 'at'>) => { const text = keptText({ ...kept, at: 0 }); return copyRich(asLines(text), text) }
const noSave = async () => ({ revision: 0 })

export function Workbench({ brief, keyword, host, siteName, target, draft, canEdit, save, upload, addresses = keptAddresses, crumb, actions, footer, pages, edit, writerBrief, readImport, bringIn, chooseFacts, ignoreFacts, siteChoice, linkPages, ai, done, wordpress, keepAs, keepUnsaved, history }: {
  brief: Brief
  keyword: string
  /** The site's host name, for the preview of the page in search results. */
  host?: string
  /** What the site is called here, above its address in that preview. */
  siteName?: string
  target: number
  draft: DraftState
  canEdit: boolean
  save: (draft: DraftBody, revision: number) => Promise<Saved>
  /** Set where images can be uploaded: sends a file and gives back its address, and the largest file taken. */
  upload?: { send: (file: File) => Promise<string>; maxBytes: number }
  /** Where this person sees uploaded images, and the addresses an export gives them. */
  addresses?: ImageAddresses
  crumb?: ReactNode
  actions?: ReactNode
  footer?: ReactNode
  readImport?: (url: string, onProgress: (text: string) => void, signal: AbortSignal) => Promise<{ doc: JSONContent; meta: PageMeta; slug: string; social: PageMeta }>
  /** The live page this brief is for: brought in by itself while the draft is empty. */
  bringIn?: string | null
  /** Set for the brief's owner: lets them change which pages the brief reads. */
  pages?: PagesControl
  /** Set for the brief's owner: lets them leave terms out and add their own. */
  edit?: TermsControl
  /** Instructions for the writer, shown beside the draft. Never scored, never part of a draft export. */
  writerBrief?: WriterBriefControl
  /** Saves the writer's mark on what AI answers say. Left out where the marks can only be seen. */
  chooseFacts?: ChooseFacts
  ignoreFacts?: IgnoreFacts
  /** Where the pages of the site this draft could link to come from. */
  linkPages?: LinksSource
  siteChoice?: SiteChoice
  /** The AI search score's split and the ranking pages' parts. `checks` is the brief's id where this person can start a check. */
  ai: { weights: AiWeights; pages: AiPage[] | null; checks?: string }
  /** Marks the draft done, or undoes it. Left out where this person may only see the status. */
  done?: DoneControl
  /** The brief's WordPress section: set for people who may see it. `manages` is whether they can connect a site. */
  wordpress?: { briefId: string; manages: boolean }
  /** Earlier versions of the draft. Left out where this person may not see them. */
  history?: HistorySource
  /** Where writing this tab could not save is kept in the browser: the brief's id, or a share link's own place. */
  keepAs?: string | { userId: string; briefId: string }
  /** Keeps what a save refused as stale would have written, beside the draft. */
  keepUnsaved?: (draft: DraftBody, revision: number) => Promise<UnsavedKept>
}) {
  const [doc, setDoc] = useState<JSONContent>(draft.doc)
  const initialDoc = useRef(draft.doc)
  const [meta, setMeta] = useState<PageMeta>({ title: draft.seo_title, description: draft.description })
  // What the next save sends, whichever of the two changed last.
  const [slug, setSlug] = useState(draft.slug ?? '')
  const [props, setProps] = useState<Properties>(() => propertiesOf(draft.properties))
  const current = useRef({ doc: draft.doc, meta, slug, props })
  // The slug is saved as a slug, whatever is in the box. One that cannot be made into a slug is left out, so the saved one stays.
  // The slug the server holds once the latest save lands: the last one a save sent, as text that can't be a slug is never sent.
  const keptSlug = useRef(savedSlug(draft.slug ?? ''))
  const bodyOf = ({ doc, meta, slug, props }: typeof current.current): DraftBody => (
    { doc, seo_title: meta.title, description: meta.description, ...(unusable(slug) ? {} : { slug: savedSlug(slug) }), properties: propertiesBody(props) }
  )
  const body = () => bodyOf(current.current)
  const [panel, setPanel] = useState(true)
  // Brief or Publishing in the side panel, remembered per browser. A reader sees the switch only when a property is set
  // or a post was sent,
  // as with an empty writer's brief; the score chip, under 1024 px, always opens the brief: a tap on a score wants the score.
  const [wantsProperties, rememberProperties] = useRememberedOpen(SIDE_KEY, false)
  const [scoreFirst, setScoreFirst] = useState(false)
  const [, setSeoOpen] = useRememberedOpen(SEO_FIELDS_KEY)
  const settle = useRef<() => Promise<number | null>>(async () => null)
  const sendState = useSend(wordpress?.briefId, () => settle.current())
  const hasProperties = canEdit || anySet(props, slug) || sendState.info.seen.length > 0
  const side: 'brief' | 'properties' = hasProperties && wantsProperties && !scoreFirst ? 'properties' : 'brief'
  const pickSide = (next: 'brief' | 'properties') => { setScoreFirst(false); rememberProperties(next === 'properties') }
  // Under 1024px there is no room for the brief beside the page: it slides over it instead, and starts closed.
  const phoneWidth = useNarrow(1024)
  // In focus mode the page has the window at every width, and the brief is the drawer phones use.
  // The panel's own open or closed is kept for when focus mode ends.
  const [focus, rememberFocus] = useFocusMode()
  const narrow = phoneWidth || focus
  // The chip opened the drawer on Brief; once the brief is beside the page again, it shows the side last chosen.
  useEffect(() => {
    if (!narrow) setScoreFirst(false)
  }, [narrow])
  const [drawer, setDrawer] = useState(false)
  const shown = narrow ? drawer : panel
  const show = (on: boolean) => (narrow ? setDrawer(on) : setPanel(on))
  const opener = useRef<HTMLButtonElement>(null)
  const closer = useRef<HTMLButtonElement>(null)
  // The search result preview takes the person to the SEO fields above the draft, unfolded, with the drawer out of the way.
  const toSeoFields = () => {
    setSeoOpen(true)
    if (narrow) setDrawer(false)
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const fields = document.querySelector<HTMLElement>('[data-seo-fields]')
      fields?.scrollIntoView({ block: 'start' })
      const input = fields?.querySelector<HTMLInputElement>('input:not(:disabled)')
      // A reader's fields are read only: focus goes back to what opened the drawer, as closing it does.
      if (input) input.focus({ preventScroll: true })
      else opener.current?.focus()
    }))
  }
  const closeDrawer = () => {
    setDrawer(false)
    // Back to where the person was, once the button that opens it is on the page again.
    requestAnimationFrame(() => opener.current?.focus())
  }
  useEffect(() => {
    if (narrow && drawer) closer.current?.focus()
  }, [narrow, drawer])
  // The phone's menu drawer opened (from a keyboard, past this one): this one steps aside.
  useEffect(() => {
    const away = () => setDrawer(false)
    window.addEventListener(MENU_OPENED, away)
    return () => window.removeEventListener(MENU_OPENED, away)
  }, [])
  useTitle(keyword)
  const [finding, setFinding] = useState(false)
  const [focusSaid, setFocusSaid] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const page = useRef<HTMLDivElement>(null)
  useWriting(page)
  const focusOn = useRef<HTMLButtonElement>(null)
  const focusOff = useRef<HTMLButtonElement>(null)
  // What toggling must put back once the screen has changed around the page: focus on the
  // button that took its place, and the draft where it was in the window.
  const toggled = useRef<{ onButton: boolean; anchor: { pos: number; top: number } | null } | null>(null)
  const toggleFocus = () => {
    const active = document.activeElement
    toggled.current = { onButton: active === focusOn.current || active === focusOff.current, anchor: draftAnchor() }
    setDrawer(false)
    setFocusSaid(focusMessage(!focus))
    rememberFocus(!focus)
  }
  // The frame around the editor steps back while focus mode is on, and comes back when the editor goes.
  useFocusFrame(focus)
  const [look, setLook] = useLook()
  const [exported, setExported] = useState<'copied' | 'word' | 'failed' | null>(null)
  // Every export reads the draft's own editor. The writer's brief is a separate editor, so it is never in one.
  // The draft's page properties go with it, as the draft stands; Copy takes the text alone.
  // The slug a save would keep, as a save would work it out: what is in the box, or the last one sent when it can't be a slug.
  const pageNow = (json: JSONContent) => pageOf(meta, unusable(slug) ? keptSlug.current : savedSlug(slug), props, json, addresses.outside, addresses, host)
  const exports = () => (editor ? draftExports(editor, addresses.outside, pageNow(editor.getJSON())) : null)
  // An image put back after the page loaded, through a link, has no address for a copy until a
  // save answers with one. An export waits for that save rather than carry an address that needs a session.
  const readyToExport = async () => {
    if (editor && unknownImages(editor.getJSON(), addresses).length) await autosave.settle()
  }
  const copyDraft = async () => {
    await readyToExport()
    const out = exports()
    if (!out) return
    const ok = await copyRich(out.html, out.text)
    setExported(ok ? 'copied' : 'failed')
    window.setTimeout(() => setExported(null), 2500)
  }
  const downloadWord = async () => {
    setExported('word')
    try {
      await readyToExport()
      const json = exports()?.json ?? doc
      const file = await toDocx(json, { title: meta.title.trim() || keyword, description: meta.description.trim(), custom: propertyFields(pageNow(json)), picture: loadPicture, addresses })
      download(fileName(keyword, 'docx'), file, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
      setExported(null)
    } catch {
      setExported('failed')
      window.setTimeout(() => setExported(null), 2500)
    }
  }
  // The brief as a document, with the instructions as they are on screen, unsaved words included.
  const makeBrief: MakeBrief = async () => {
    // An image put back in the instructions waits for the save that gives it an address, as in a draft export.
    if (writer && unknownImages(writer.getJSON(), addresses).length) await writerSave.settle()
    return { name: briefFileName(brief.keyword), markdown: briefMarkdown({ brief, instructions: writer?.getJSON(), ignored: ignoredFacts.ignored, outside: addressesNow.current.outside }) }
  }
  // Why the server did not keep the slug it was sent, while the rest was saved: shown under the slug field.
  const [slugNote, setSlugNote] = useState<string | null>(null)
  const lastNote = useRef<string | null>(null)
  // A body is built at every edit and only the last is sent, so the slug is noted when a save is made, not when a body is.
  const autosave = useAutosave(draft.revision, async (sent: DraftBody, revision: number) => {
    if (sent.slug !== undefined) keptSlug.current = sent.slug
    const saved = await save(sent, revision)
    lastNote.current = saved.slug_note ?? null
    // A reply for a slug the writer has since changed says nothing about the one now in the box.
    if (sent.slug === undefined) setSlugNote(null)
    else if (sent.slug === (unusable(current.current.slug) ? sent.slug : savedSlug(current.current.slug))) setSlugNote(saved.slug_note ?? null)
    return saved
  })
  const doneState = useDone(draft.done, draft, canEdit ? done : undefined, async () => { await autosave.settle(); return autosave.saved() ? autosave.revision() : null })
  settle.current = async () => { await autosave.settle(); return autosave.saved() ? autosave.revision() : null }
  const past = useHistory(history, () => settle.current())
  const [confirming, setConfirming] = useState<'' | 'new' | 'asked'>('')
  const doneNow = useRef(doneState)
  doneNow.current = doneState
  const addressesNow = useRef(addresses)
  addressesNow.current = addresses
  // Images already sent for an address, so one the save cannot place is not sent again on every keystroke.
  const asked = useRef(new Set<string>())
  const onChange = useCallback((next: JSONContent) => {
    current.current.doc = next
    setDoc(next)
    doneNow.current.edited()
    autosave.changed(body())
    // A copy made with the keyboard cannot wait, so an image that needs an address is saved at once.
    const fresh = unknownImages(next, addressesNow.current).filter((id) => !asked.current.has(id))
    if (fresh.length) {
      fresh.forEach((id) => asked.current.add(id))
      void autosave.settle()
    }
  }, [autosave])
  const onMeta = (next: PageMeta) => { current.current.meta = next; setMeta(next); doneNow.current.edited(); autosave.changed(body()) }
  const onSlug = (next: string) => { current.current.slug = next; setSlug(next); setSlugNote(null); doneNow.current.edited(); autosave.changed(body()) }
  const onProps = (next: Properties) => { current.current.props = next; setProps(next); doneNow.current.edited(); autosave.changed(body()) }
  const [imageError, setImageError] = useState<string | null>(null)
  const uploads = useMemo(() => (canEdit && upload ? { ...upload, onError: setImageError } : null), [canEdit, upload])
  const factChoices = useFactChoices(choicesOf(draft.facts_ticked, draft.facts_missing), canEdit ? chooseFacts : undefined, choicesOf)
  const ignoredFacts = useIgnoredFacts(draft.facts_ignored ?? [], canEdit ? ignoreFacts : undefined)
  const aiCheck = useAiCheck(brief, { check: draft.ai_check ?? null, pages: ai.pages, weights: ai.weights }, canEdit ? ai.checks : undefined, async () => { await autosave.settle(); return autosave.saved() ? autosave.revision() : null })
  const aiInput = useMemo(() => aiInputOf(brief, aiCheck.check, factChoices.choices, aiCheck.weights), [brief, aiCheck.check, factChoices.choices, aiCheck.weights])
  const writerSave = useAutosave(writerBrief?.revision ?? 0, async (sent: JSONContent, revision: number) => {
    if (!writerBrief) return noSave()
    const kept = await writerBrief.save(sent, revision)
    carryRead(writerBrief.readAs, revision, kept.revision)
    return kept
  })
  // The writer's brief as last typed, to keep in the browser if this tab has to stop.
  const writerLatest = useRef<JSONContent | null>(null)
  const writerChanged = useCallback((next: JSONContent) => {
    writerLatest.current = next
    writerSave.changed(next)
  }, [writerSave.changed])
  const canEditBrief = Boolean(writerBrief?.canEdit)
  const writer = useWriterBriefEditor({ doc: writerBrief?.doc ?? { type: 'doc', content: [{ type: 'paragraph' }] }, editable: canEditBrief, onChange: writerChanged, addresses })
  // Instructions this browser has not shown yet open by themselves, so a writer cannot miss them (decision 0087).
  const [writerAsked, setWriterAsked] = useState(() => Boolean(writerBrief) && !isBlank(writerBrief!.doc) && readRevision(writerBrief!.readAs) === null)
  // A table headed "Brief" was just pasted into the draft: it stays there until the person says to move it.
  const [briefTable, setBriefTable] = useState(false)
  const [moving, setMoving] = useState(false)
  const [moveError, setMoveError] = useState<string | null>(null)
  const onBriefTable = useCallback((on: boolean) => { setBriefTable(on); if (!on) setMoveError(null) }, [])
  // While an imported page is saved, nothing else in the draft may change: the screen then shows what was saved.
  const [importSaving, setImportSaving] = useState(false)
  const editor = useDraft({ doc: draft.doc, editable: canEdit, onChange, onFind: () => setFinding(true), uploads, onBriefTable, addresses })
  // A place in the draft and where it sits in the window: the caret when it can be seen, otherwise
  // the first line showing.
  function draftAnchor(): { pos: number; top: number } | null {
    const box = scroller.current?.getBoundingClientRect()
    if (!editor || editor.isDestroyed || !box) return null
    const view = editor.view
    try {
      const head = view.state.selection.head
      const caret = view.coordsAtPos(head)
      if (view.hasFocus() && caret.top >= box.top && caret.bottom <= box.bottom) return { pos: head, top: caret.top }
      const content = view.dom.getBoundingClientRect()
      const at = view.posAtCoords({ left: content.left + 1, top: Math.max(box.top, content.top) + 1 })
      return at ? { pos: at.pos, top: view.coordsAtPos(at.pos).top } : null
    } catch {
      return null
    }
  }
  useLayoutEffect(() => {
    const was = toggled.current
    if (!was) return
    toggled.current = null
    // The frame around the page changes in the next render, so this waits until that is done, before
    // the window is painted.
    const frame = requestAnimationFrame(() => {
      // Pressed from the bar, or focus was on something that has now gone (the app bar, the menu, the
      // panel): the button in its place takes it.
      const lost = !document.activeElement || document.activeElement === document.body
      if (was.onButton || lost) (focus ? focusOff : focusOn).current?.focus({ preventScroll: true })
      // The draft where it was in the window, and in sight.
      const page = scroller.current
      if (!was.anchor || !page || !editor || editor.isDestroyed) return
      try {
        const box = page.getBoundingClientRect()
        const now = editor.view.coordsAtPos(was.anchor.pos)
        let by = now.top - was.anchor.top
        const height = now.bottom - now.top
        // Kept in sight where the page shrank under it.
        by = Math.max(by, now.top - box.bottom + height)
        by = Math.min(by, now.top - box.top)
        page.scrollTop += by
      } catch {
        // The draft changed under it; the page stays where the browser put it.
      }
    })
    return () => cancelAnimationFrame(frame)
  }, [focus, editor])
  const moveTable = async () => {
    if (!editor || !writer || moving) return
    setMoving(true)
    setMoveError(null)
    // The writer's brief is saved with the table before the table leaves the draft.
    const result = await moveBriefTable(editor, writer, writerSave.saveNow)
    setMoving(false)
    if (result?.ok) {
      setWriterAsked(true)
      setScoreFirst(true)
      show(true)
    } else if (result && result.status !== 409) {
      setMoveError(result.status === 413 ? 'The instructions would be too long with this table, so it is still in the draft.' : 'The table could not be moved, so it is still in the draft. Try again.')
    }
  }
  const importPage = async (url: string, onProgress: (text: string) => void, signal: AbortSignal, hold: () => void) => {
    if (!editor || !readImport) return
    // An image arriving later would be saved over the import, so nothing is imported until it is in.
    const uploading = 'An image is still uploading. Import once it is in the draft.'
    if (uploadsPending(editor)) throw new Error(uploading)
    const started = current.current.doc
    const next = await readImport(url, onProgress, signal)
    if (signal.aborted || current.current.doc !== started) return
    if (uploadsPending(editor)) throw new Error(uploading)
    hold()
    setImportSaving(true)
    // Not only typing: nothing at all may change the draft until the save is settled.
    editor.setEditable(false, false)
    editor.registerPlugin(new Plugin({ key: importing, filterTransaction: (tr) => !tr.docChanged }))
    let stale = false
    try {
      // The live page's own title, description and slug, unless one was written here first.
      const now = current.current
      const filled = {
        meta: { title: now.meta.title.trim() ? now.meta.title : next.meta.title, description: now.meta.description.trim() ? now.meta.description : next.meta.description },
        slug: now.slug.trim() ? now.slug : savedSlug(next.slug),
        props: {
          ...now.props,
          socialTitle: now.props.socialTitle.trim() ? now.props.socialTitle : next.social.title,
          socialDescription: now.props.socialDescription.trim() ? now.props.socialDescription : next.social.description,
        },
      }
      const sent: DraftBody = { ...bodyOf({ ...now, ...filled }), doc: next.doc, source: 'import' }
      const saved = await autosave.saveNow(sent)
      if (!saved.ok) {
        stale = saved.status === 409
        if (stale) throw new Error('This draft was changed somewhere else. Reload to get the latest.')
        if (saved.status === 413) throw new Error('The draft is too long to save.')
        throw new Error('We couldn’t save that draft. Try again.')
      }
      doneNow.current.edited()
      // Nothing could change while it saved, so the draft is now exactly what the server kept.
      current.current = { doc: sent.doc, ...filled }
      setDoc(sent.doc)
      setMeta(filled.meta)
      setSlug(filled.slug)
      setProps(filled.props)
      setSlugNote(lastNote.current)
      editor.unregisterPlugin(importing)
      editor.commands.setContent(sent.doc, { emitUpdate: false })
    } finally {
      editor.unregisterPlugin(importing)
      setImportSaving(false)
      // A stale copy is frozen instead, and stays so.
      if (!stale) editor.setEditable(canEdit, false)
    }
  }
  const scored = useScore(brief, doc, meta, aiInput)
  const result = scored?.result ?? null
  const conflict = autosave.state === 'conflict'
  const linking = useLinks(editor, linkPages, doc, canEdit && !conflict && !importSaving, brief, host, siteChoice)
  // A phone's panel went away to show some words in the draft: it comes back to the row they were in.
  const [backToLinks, setBackToLinks] = useState(false)
  // Once only: after that the panel opens where it always does.
  useEffect(() => { if (shown) setBackToLinks(false) }, [shown])
  const showLink = () => { setBackToLinks(true); closeDrawer() }
  // Earlier versions. The list takes the side panel's place, and a version the draft's: the draft's own editor stays
  // where it is behind it, with what is typed in it still being saved.
  const historyOpener = useRef<HTMLButtonElement>(null)
  const openHistory = () => { setDrawer(false); void past.start() }
  const closeHistory = () => {
    past.close()
    requestAnimationFrame(() => historyOpener.current?.focus())
  }
  const historyBack = () => (past.picked ? past.leave() : closeHistory())
  const [restoring, setRestoring] = useState<{ version: VersionFull; then: Held; now: Held } | null>(null)
  const [restoreError, setRestoreError] = useState('')
  // What stopped a restore is about the version that was open then.
  const pickedNow = useRef<string | undefined>(undefined)
  pickedNow.current = past.picked?.id
  useEffect(() => { setRestoreError(''); setRestoring(null) }, [past.picked?.id])
  // An image being uploaded in Publishing is chosen when it arrives, even with Publishing out of sight.
  const choosing = useRef(0)
  const choosesImages = useMemo(() => uploads && {
    ...uploads,
    send: async (file: File) => {
      choosing.current++
      // Let go of only once the image has been put in place.
      try { return await uploads.send(file) } finally { window.setTimeout(() => { choosing.current-- }, 0) }
    },
  }, [uploads])
  const [putBackNote, setPutBackNote] = useState<{ kept: string; text: string } | null>(null)
  const cannotRestore = conflict ? 'This draft was changed somewhere else. Reload to get the latest, then restore.' : ''
  const unsavedYet = 'Your latest changes are not saved yet, so nothing was put back. Try again once they are.'
  // Everything a restore could write over is saved first, the marks on facts among it.
  const readyToRestore = async (): Promise<string | null> => {
    if (!editor) return unsavedYet
    if (uploadsPending(editor) || choosing.current) return 'An image is still uploading. Restore once it is in place.'
    await factChoices.saver.settle()
    return (await settle.current()) === null || factChoices.saver.sending() ? unsavedYet : null
  }
  const draftHeld = (from: Editor): Held => {
    const now = current.current
    const choice = (wanted: 'covered' | 'missing') => Object.entries(factChoices.choices).filter(([, c]) => c === wanted).map(([fact]) => fact)
    return { doc: from.getJSON(), words: result?.words ?? draft.words, title: now.meta.title, description: now.meta.description, slug: keptSlug.current, props: now.props, ticked: choice('covered'), missing: choice('missing') }
  }
  // Once someone else has saved, the draft is no longer the one on this screen.
  const draftNow = async (): Promise<Held> => (conflict || !editor ? history!.current() : draftHeld(editor))
  const askRestore = async (version: VersionFull, reader: Editor) => {
    setRestoreError('')
    const wrong = await readyToRestore()
    // Another version was opened, or this one closed, while that saved.
    if (pickedNow.current !== version.id) return
    if (wrong || !editor) return setRestoreError(wrong ?? unsavedYet)
    setRestoring({ version, then: heldOf(version, reader.getJSON()), now: draftHeld(editor) })
  }
  const restore = async (id: string, parts: RestorePart[], note: (back: Restored) => { kept: string; text: string } | null): Promise<string | null> => {
    if (!history || !editor) return unsavedYet
    // As for an import: nothing at all may change the draft until the server has answered.
    setImportSaving(true)
    editor.setEditable(false, false)
    editor.registerPlugin(new Plugin({ key: importing, filterTransaction: (tr) => !tr.docChanged }))
    let stale = false
    try {
      const wrong = await readyToRestore()
      if (wrong) return wrong
      let back: Restored | null = null
      const done = await autosave.replace(async (revision) => (back = await history.restore(id, parts, revision)))
      if (!done.ok || !back) {
        stale = done.ok === false && done.status === 409
        return stale ? cannotRestoreStale : (done.ok === false && done.error) || 'That could not be put back. Try again.'
      }
      const got: Restored = back
      const next = { doc: got.doc, meta: { title: got.seo_title, description: got.description }, slug: got.slug ?? '', props: propertiesOf(got.properties) }
      doneNow.current.edited()
      current.current = next
      keptSlug.current = savedSlug(next.slug)
      setDoc(next.doc)
      setMeta(next.meta)
      setSlug(next.slug)
      setProps(next.props)
      setSlugNote(null)
      factChoices.reset(choicesOf(got.facts_ticked, got.facts_missing))
      editor.unregisterPlugin(importing)
      editor.commands.setContent(next.doc, { emitUpdate: false })
      setPutBackNote(note(got))
      return null
    } finally {
      editor.unregisterPlugin(importing)
      setImportSaving(false)
      if (!stale) editor.setEditable(canEdit, false)
    }
  }
  const undoRestore = async () => {
    if (!putBackNote) return
    const wrong = await restore(putBackNote.kept, ALL_PARTS, () => null)
    if (wrong) setPutBackNote({ ...putBackNote, text: wrong })
  }
  const header = headerSave(autosave.state, writerBrief && canEditBrief ? writerSave.state : 'saved', autosave.reason)
  // Goes to the end so nothing already written moves. The draft keeps its place and its focus.
  const addHeading = useCallback((level: 2 | 3, text: string) => {
    editor?.chain().insertContentAt(editor.state.doc.content.size, { type: 'heading', attrs: { level }, content: [{ type: 'text', text }] }).run()
  }, [editor])

  useEffect(() => {
    if (conflict && editor) freeze(editor)
  }, [conflict, editor])
  const writerConflict = writerSave.state === 'conflict'
  useEffect(() => {
    if (writerConflict && writer) freeze(writer)
  }, [writerConflict, writer])
  useSaveBeforeLeaving([autosave, writerSave, factChoices.saver, ignoredFacts.saver, linking.saver], () => keepClash.current())

  // What is not saved is kept in this browser while there is trouble saving it, and offered back when the
  // brief is opened again: the connection may not come back before the tab is closed.
  const userId = useSignedIn()?.user.id
  const [opening] = useState(newOpening)
  const keepFor = typeof keepAs === 'string' ? (userId ? { userId, briefId: keepAs } : null) : keepAs ?? null
  const keeper = keepFor ? { ...keepFor, opening } : null
  // Another tab moved the session to a different workspace: this tab stops writing until it is reloaded.
  const stopped = useRef(false)
  const keptOwn = useRef(false)
  // An older copy just put back: the browser has it until what it was put into is saved.
  const putBackFrom = useRef<string | null>(null)
  const [noRoom, setNoRoom] = useState(false)
  /** Whether everything not saved is in the browser now. */
  const keepHere = (): boolean => {
    if (!keeper) return false
    const draft = autosave.losing() ? body() : undefined
    const writerText = writerSave.losing() ? writerLatest.current ?? undefined : undefined
    if (!draft && !writerText) return true
    const done = keepWriting(keeper, { draft, draftRevision: autosave.revision(), writer: writerText, writerRevision: writerSave.revision() })
    keptOwn.current ||= done
    setNoRoom(!done)
    return done
  }
  const forgetHere = () => {
    setNoRoom(false)
    if (keeper && keptOwn.current) forgetOwn(keeper)
    keptOwn.current = false
    if (putBackFrom.current) forgetWriting(putBackFrom.current)
    putBackFrom.current = null
  }
  const keeping = useRef({ keepHere, forgetHere })
  keeping.current = { keepHere, forgetHere }
  useEffect(() => {
    if (stopped.current) return
    // A stale copy whose typing is kept elsewhere has nothing to lose, so it doesn't hold back the other's.
    if (!autosave.losing() && !writerSave.losing()) return keeping.current.forgetHere()
    if (!trouble(autosave.state) && !trouble(writerSave.state)) return
    const soon = window.setTimeout(() => keeping.current.keepHere(), 500)
    return () => window.clearTimeout(soon)
  }, [autosave.state, writerSave.state, doc, meta, slug, props])
  useEffect(() => {
    // The last chance on a phone, where a tab in the background can be closed without a word.
    const going = () => { if (!stopped.current && document.visibilityState === 'hidden') keeping.current.keepHere() }
    window.addEventListener('pagehide', going)
    document.addEventListener('visibilitychange', going)
    return () => {
      window.removeEventListener('pagehide', going)
      document.removeEventListener('visibilitychange', going)
    }
  }, [])

  // Someone else saved first. What was typed here is sent to be kept beside the draft (decision 0130), and
  // stays in the browser until the server says it has it.
  const [clash, setClash] = useState<{ how: 'sending' | 'kept' | 'saved' | 'here' | 'nowhere'; id?: string | null } | null>(null)
  const sendingClash = useRef<Promise<void> | null>(null)
  const sendClash = async () => {
    const [mine, over] = [body(), autosave.revision()]
    const here = keepHere()
    setClash({ how: 'sending' })
    try {
      if (!keepUnsaved) throw new Error('There is nowhere to send it')
      const got = await keepUnsaved(mine, over)
      autosave.discard()
      forgetHere()
      // The instructions may still be unsaved, and are kept on their own.
      keepHere()
      setClash({ how: got.saved ? 'saved' : 'kept', id: got.id })
    } catch {
      setClash({ how: here ? 'here' : 'nowhere' })
      // Leaving tries once more.
      sendingClash.current = null
    }
  }
  const keepClash = useRef<() => Promise<void>>(async () => {})
  keepClash.current = async () => {
    if (!autosave.stale() || !autosave.losing()) return
    await (sendingClash.current ??= sendClash())
  }
  useEffect(() => { if (conflict) void keepClash.current() }, [conflict])
  const [copiedMine, setCopiedMine] = useState<boolean | null>(null)
  const copyMine = async () => setCopiedMine(await copyWriting({ draft: body() }))
  const copyMineButton = <button className="btn bg-(--page-bg) text-foreground" onClick={() => void copyMine()}>{copiedMine ? 'Copied' : copiedMine === false ? 'Couldn’t copy. Try again' : 'Copy it'}</button>

  const movedAway = useRef<() => void>(() => {})
  // Only the first notice keeps anything: by a later one the savers are dropped, and what it
  // would keep could leave out what the first kept.
  movedAway.current = () => {
    if (stopped.current) return
    stopped.current = true
    keepHere()
    autosave.discard()
    writerSave.discard()
    if (editor && !editor.isDestroyed) editor.setEditable(false, false)
    if (writer && !writer.isDestroyed) writer.setEditable(false, false)
  }
  useEffect(() => {
    const stop = () => movedAway.current()
    window.addEventListener(WORKSPACE_MOVED, stop)
    return () => window.removeEventListener(WORKSPACE_MOVED, stop)
  }, [])
  const [kept, setKept] = useState(() => (keeper ? keptWriting(keeper.userId, keeper.briefId) : null))
  // Put back only over the copy it was written over: one saved since (by someone else, or this
  // person in another tab) is never overwritten by it. Otherwise it can be copied instead.
  // Compared with what the savers hold now, so a save in this tab after the reload counts too.
  const stands = () => Boolean(kept) && canEdit
    && (!kept?.draft || (!autosave.stale() && kept.draftRevision === autosave.revision()))
    && (!kept?.writer || (canEditBrief && !writerSave.stale() && kept.writerRevision === writerSave.revision()))
  // Nor over anything typed since that has not been saved: it would be gone for good.
  const typedSince = () => Boolean((kept?.draft && autosave.losing()) || (kept?.writer && writerSave.losing()))
  const fits = stands() && !typedSince()
  const [copiedKept, setCopiedKept] = useState<boolean | null>(null)
  const putBack = () => {
    if (!kept || !keeper || !stands() || typedSince()) return
    putBackFrom.current = kept.id
    if (kept.draft && editor) {
      onMeta({ title: kept.draft.seo_title, description: kept.draft.description })
      if (kept.draft.slug !== undefined) onSlug(kept.draft.slug)
      if (kept.draft.properties) onProps(restored(kept.draft.properties))
      editor.commands.setContent(kept.draft.doc)
    }
    if (kept.writer && writer) writer.commands.setContent(kept.writer)
    setKept(null)
    // Forgotten once it is saved: until then the browser still has it. Told on the way that the
    // workspace moved again, this tab has just kept it afresh, and gives nothing up.
    void Promise.all([autosave.settle(), writerSave.settle()]).then(() => {
      if (!stopped.current && !autosave.losing() && !writerSave.losing()) keeping.current.forgetHere()
    })
  }
  const copyKept = async () => { if (kept) setCopiedKept(await copyWriting(kept)) }
  const dropKept = () => {
    if (kept) forgetWriting(kept.id)
    setKept(null)
  }

  // The draft's marks need the brief, each term's state for its color, and whether all terms are shown.
  const states = useMemo(() => (result ? result.terms.map((t) => t.status) : []), [result])
  const statesKey = states.join()
  useEffect(() => {
    if (editor && !editor.isDestroyed) editor.view.dispatch(setTerms(editor.state.tr, { brief, status: states, all: look.terms }))
    // `states` is a new list with every score; only a change in its contents should redraw the marks.
  }, [editor, brief, statesKey, look.terms])
  // The shortcut toggles focus mode anywhere on this screen. In focus mode, Escape closes one thing
  // at a time from the top: a popover or menu, then find and replace, then the brief's drawer, then
  // focus mode itself. Read before anything else handles the key, so what is open is seen as it was
  // when Escape was pressed. A popover, a dialog, the find bar and the drawer close themselves when
  // the key is pressed in them; the draft always marks Escape handled, so that mark cannot say.
  const keys = useRef<(e: KeyboardEvent) => void>(() => {})
  keys.current = (e) => {
    if (e.isComposing) return
    // An open dialog, popover or menu keeps the keys to itself, and closes itself on Escape.
    if (document.querySelector('[data-popup-open], [role="dialog"][data-open], [role="dialog"][aria-modal="true"], [role="alertdialog"]')) return
    if (isFocusShortcut(e)) {
      e.preventDefault()
      // Held down, it changes once, not with every repeat.
      if (!e.repeat) toggleFocus()
      return
    }
    if (e.key === 'Escape' && past.open) {
      e.preventDefault()
      e.stopPropagation()
      historyBack()
      return
    }
    if (e.key !== 'Escape' || !focus) return
    const target = e.target instanceof Element ? e.target : null
    // The drawer lies over the page, so with it open Escape is the drawer's, wherever focus is: a view
    // in the brief goes back one step first, as it does in the drawer. Focus in the page stays there.
    if (drawer && !target?.closest('aside')) {
      e.preventDefault()
      // The find bar and the brief's own listener must not take the same key as well.
      e.stopPropagation()
      const back = document.querySelector<HTMLButtonElement>('aside [data-view-open] button[aria-label="Back"]')
      if (back) back.click()
      else if (!target || target === document.body) closeDrawer()
      else setDrawer(false)
      return
    }
    if (target?.closest('[role="search"], aside, [role="dialog"], [role="listbox"]')) return
    e.preventDefault()
    if (finding) {
      setFinding(false)
      editor?.commands.focus()
    }
    // Escape held down closes what is open, one at a time, but does not go on to leave focus mode.
    else if (!e.repeat) toggleFocus()
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keys.current(e)
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [])
  const stepTerm = useCallback((id: string | null, step: -1 | 0 | 1) => {
    if (!editor || editor.isDestroyed) return { at: 0, of: 0 }
    const term = id === null ? -1 : brief.terms.findIndex((t) => t.id === id)
    return showTerm(editor.view, term < 0 ? null : term, step)
  }, [editor, brief])

  return (
    <div className="flex h-full gap-2">
      {past.picked && <VersionPage state={past} brief={brief} keyword={keyword} addresses={addresses} draftNow={draftNow} cannot={cannotRestore} wrong={restoreError} takesFocus={narrow} onBack={past.leave} onRestore={(version, reader) => void askRestore(version, reader)} />}
      {restoring && past.picked && (
        <RestoreDialog
          key={restoring.version.id} {...restoring} inWordPress={!sendState.known ? 'unknown' : sendState.info.publications.some((p) => p.post !== null || p.sent_at !== null || p.sending) ? 'yes' : 'no'} onClose={() => setRestoring(null)}
          onRestore={async (parts) => {
            const wrong = await restore(restoring.version.id, parts, ({ kept }) => ({ kept, text: `The version from ${whenOf(restoring.version.at).replace(/^(Today|Yesterday)/, (d) => d.toLowerCase())} is back in your draft.` }))
            if (wrong === null) { setRestoring(null); closeHistory() }
            return wrong
          }}
        />
      )}
      <div ref={page} className={`card page min-w-0 flex-1 flex-col overflow-hidden ${past.picked ? 'hidden' : 'flex'}`}>
        {/* On a phone what doesn't fit goes to a second row. Not while writing, when the draft needs the room
            more, unless there is a problem saving, which has to be read whole. */}
        <div className={`flex h-12 flex-none items-center gap-2 border-b px-4 max-sm:h-auto max-sm:min-h-12 max-sm:flex-wrap max-sm:gap-x-1 max-sm:gap-y-1 max-sm:px-2.5 max-sm:py-2 ${canEdit && header.alarm ? '' : 'max-sm:in-data-writing:flex-nowrap!'}`}>
          {focus
            ? (
              <button ref={focusOff} type="button" className="btn flex-none" onClick={toggleFocus} title={`Leave focus (${FOCUS_KEYS})`}>
                <Minimize2 className="size-4" />Leave focus<kbd className="max-sm:hidden" aria-hidden>Esc</kbd>
              </button>
            )
            : <FileText className="size-4 flex-none text-muted-foreground max-sm:hidden" />}
          {/* Under 768 px the keyword needs the room more than the way back to the list, which the menu has. */}
          {crumb && !focus && <span className="hidden md:contents">{crumb}</span>}
          <span className="min-w-0 truncate font-medium max-lg:min-w-[100px] max-sm:flex-1 max-sm:in-data-writing:min-w-0!">{keyword}</span>
          <span
            className={`ml-auto flex-none text-[12.5px] ${canEdit && header.alarm ? 'text-over max-sm:order-last max-sm:ml-0 max-sm:basis-full max-sm:leading-snug' : 'text-muted-foreground'}`}
            role="status"
          >
            {!canEdit ? 'View only' : history
              ? <button ref={historyOpener} type="button" title="Open history" aria-label={`${header.text}. Open history`} aria-expanded={past.open} className="-mx-1.5 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-left align-middle hover:bg-accent hover:text-foreground" onClick={() => (past.open ? closeHistory() : openHistory())}><HistoryIcon className="size-3.5 flex-none" aria-hidden />{header.text}</button>
              : header.text}
            {/* On a phone there is room for the save state or the count, and the save state matters more.
                Beside the score chip, under 1024 px, a problem saving takes the count's room too. */}
            <span className={canEdit && header.alarm ? 'max-lg:hidden' : 'max-sm:hidden'}> · {(result?.words ?? draft.words).toLocaleString('en-AU')} of {brief.words.goal ? `${edit ? 'your' : 'the'} ${brief.words.goal.toLocaleString('en-AU')}-word goal` : `${brief.words.min.toLocaleString('en-AU')}+ words`}</span>
          </span>
          {/* A status region of its own: the save state's is read whole whenever it changes, so the
              message there would be said again with every save. */}
          <span className="sr-only" role="status" data-testid="focus-said">{focusSaid}</span>
          {!focus && <DoneButton state={doneState} />}
          {!focus && <SendButton state={sendState} onOpen={() => setConfirming('new')} />}
          {!focus && <Popover>
            <PopoverTrigger render={<button aria-label="Export" title="Export" className="tool flex-none" />}><Download className="size-4" /></PopoverTrigger>
            <PopoverContent align="end" className="w-52 gap-1 p-1.5 text-[13.5px]">
              <button className="nav-item" onClick={copyDraft}>{exported === 'copied' ? 'Copied' : 'Copy draft'}</button>
              <button className="nav-item" onClick={() => { const out = exports(); if (out) download(fileName(keyword, 'md'), out.markdown, 'text/markdown') }}>Download Markdown</button>
              <button className="nav-item" onClick={() => { const out = exports(); if (out) download(fileName(keyword, 'html'), out.page, 'text/html') }}>Download HTML</button>
              <button className="nav-item" disabled={exported === 'word'} onClick={downloadWord}>{exported === 'word' ? 'Making the Word file…' : 'Download Word'}</button>
              {exported === 'failed' && <p className="px-2.5 py-1 text-[12.5px] text-over" role="alert">That did not work. Try again.</p>}
            </PopoverContent>
          </Popover>}
          {!focus && <button ref={focusOn} type="button" aria-label="Focus mode" title={`Focus mode (${FOCUS_KEYS})`} aria-pressed={false} className="tool flex-none" onClick={toggleFocus}><Maximize2 className="size-4" /></button>}
          {/* Where the brief is a drawer, the score stands in for Show brief and opens it. With the
              Brief | Publishing switch, the chip always opens it on Brief: a tap on a score wants the score. */}
          {(narrow || !shown) && <ScoreChip ref={opener} plain={!narrow} score={result?.score ?? null} target={target} open={shown} onOpen={() => { if (shown) return closeDrawer(); if (narrow) setScoreFirst(true); show(true) }} />}
        </div>
        <DoneNote state={doneState} />
        <SendNote state={sendState} quiet={confirming !== ''} onChoose={(connection) => { sendState.clear(); sendState.pick(connection); setConfirming('asked') }} />
        <SendDialog state={sendState} page={{ doc, meta, slug: unusable(slug) ? keptSlug.current : savedSlug(slug), keyword, props, addresses }} open={confirming !== ''} asked={confirming === 'asked'} onOpenChange={(open) => { if (!open) setConfirming('') }} onChange={() => { setConfirming(''); past.close(); pickSide('properties'); show(true) }} />
        {/* A row of its own: the tools need the width, and the keyword and save state stay readable. */}
        <div className="flex h-10 flex-none items-center gap-0.5 overflow-x-auto border-b px-3">
          {canEdit && !conflict && <Toolbar editor={editor} className="gap-0.5" findPages={linking.control?.data?.state === 'ready' ? linking.control.find : undefined} />}
          <button type="button" aria-label="Show the brief's terms in the draft" title="Show the brief's terms in the draft" aria-pressed={look.terms} className="tool ml-auto flex-none" onClick={() => setLook({ ...look, terms: !look.terms })}><ScanText className="size-4" /></button>
          <button type="button" aria-label="Find and replace" title="Find and replace" aria-pressed={finding} className="tool flex-none" onClick={() => setFinding(!finding)}><Search className="size-4" /></button>
          {/* The page's own light or dark, apart from the app's theme: it is the writing surface that matters here. */}
          <button type="button" aria-label={look.page === 'white' ? 'Dark page' : 'Light page'} title={look.page === 'white' ? 'Dark page' : 'Light page'} className="tool flex-none" onClick={() => setLook({ ...look, page: look.page === 'white' ? 'dark' : 'white' })}>
            {look.page === 'white' ? <Moon className="size-4" /> : <Sun className="size-4" />}
          </button>
        </div>
        {finding && editor && <FindBar editor={editor} canReplace={canEdit && !conflict && !moving} onClose={() => setFinding(false)} />}
        {conflict && (
          <div className="flex flex-none flex-wrap items-center gap-3 bg-(--over-bg) px-4 py-2.5 text-(--over-fg)" role="alert">
            <span className="min-w-0 max-sm:basis-full sm:flex-1">
              {clash?.how === 'saved'
                ? 'This draft is saved, but the answer never reached this screen. Reload to keep writing.'
                : 'This draft was changed somewhere else, so this copy is now read only.'}
              {clash && clash.how !== 'saved' && ` ${clashText(clash.how, Boolean(history && clash.id))}`}
            </span>
            <span className="ml-auto flex flex-none gap-2">
              {clash?.how === 'kept' && clash.id && history
                ? <button className="btn bg-(--page-bg) text-foreground" onClick={() => { setDrawer(false); void past.openAt(clash.id!) }}>See what differs</button>
                : clash && clash.how !== 'saved' && clash.how !== 'sending' && copyMineButton}
              {/* Kept in the browser it is offered back, so the browser need not ask about losing it. Not while the
                  instructions are unsaved too: leaving keeps both again, and a discarded draft would drop out. */}
              <button className="btn bg-(--page-bg) text-foreground" disabled={clash?.how === 'sending'} onClick={() => { if (clash?.how === 'here' && !writerSave.losing()) autosave.discard(); window.location.reload() }}>Reload the latest</button>
            </span>
          </div>
        )}
        {!conflict && (autosave.state === 'refused' && autosave.shut() ? (
          <div className="flex flex-none flex-wrap items-center gap-3 bg-(--over-bg) px-4 py-2.5 text-(--over-fg)" role="alert">
            <span className="min-w-0 flex-1">What you typed since the last save can’t be saved here anymore.</span>
            {copyMineButton}
          </div>
        ) : noRoom && trouble(autosave.state) && (
          <div className="flex flex-none flex-wrap items-center gap-3 bg-(--over-bg) px-4 py-2.5 text-(--over-fg)" role="alert">
            <span className="min-w-0 flex-1">This browser has no room to keep what isn’t saved yet. Leave this page open until it saves.</span>
            {copyMineButton}
          </div>
        ))}
        {briefTable && canEdit && canEditBrief && !conflict && !writerConflict && (
          <div className="flex flex-none flex-wrap items-center gap-x-3 gap-y-2 bg-muted px-4 py-2.5" role="status">
            {/* On a phone the question takes a line of its own and the buttons sit under it. */}
            <span className="min-w-0 basis-full sm:flex-1 sm:basis-0">
              This paste starts with a brief table. Move it to the instructions, where it is not scored or exported?
              {moveError && <span className="mt-1 block text-over" role="alert">{moveError}</span>}
            </span>
            <span className="ml-auto flex flex-none gap-2">
              <button className="btn bg-(--page-bg)" disabled={moving} onClick={() => editor && keepBriefTable(editor)}>Keep in draft</button>
              <button className="flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-60" disabled={moving} onClick={() => void moveTable()}>{moving ? 'Moving…' : 'Move to instructions'}</button>
            </span>
          </div>
        )}
        {kept && editor && (
          <div className="flex flex-none flex-wrap items-center gap-3 bg-(--low-bg) px-4 py-2.5" role="status">
            {fits
              ? 'This browser kept writing you had not saved here.'
              : `This browser kept writing you had not saved here, but ${stands() ? 'you have typed since' : 'this brief was saved since'}, so it can’t be put back over that. Copy it to add what you need.`}
            <span className="ml-auto flex flex-none gap-2">
              <button className="btn bg-(--page-bg)" onClick={dropKept}>Discard it</button>
              {fits
                ? <button className="flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90" onClick={putBack}>Put it back</button>
                : <button className="btn bg-(--page-bg)" onClick={() => void copyKept()}>{copiedKept ? 'Copied' : copiedKept === false ? 'Couldn’t copy. Try again' : 'Copy it'}</button>}
            </span>
          </div>
        )}
        {putBackNote && (
          <div className="flex flex-none flex-wrap items-center gap-3 bg-muted px-4 py-2.5" role="status">
            {putBackNote.text}
            <span className="ml-auto flex flex-none gap-2">
              <button className="btn bg-(--page-bg)" disabled={importSaving || conflict} onClick={() => void undoRestore()}>Undo</button>
              <button className="btn bg-(--page-bg)" onClick={() => setPutBackNote(null)}>Dismiss</button>
            </span>
          </div>
        )}
        {imageError && (
          <div className="flex flex-none flex-wrap items-center gap-3 bg-(--over-bg) px-4 py-2.5 text-(--over-fg)" role="alert">
            {imageError}
            <button className="btn ml-auto bg-(--page-bg) text-foreground" onClick={() => setImageError(null)}>Dismiss</button>
          </div>
        )}
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-10 pt-12 max-md:px-5 max-md:pt-8">
          <MetaFields brief={brief} meta={meta} editable={canEdit && !conflict && !importSaving} onChange={onMeta} slug={slug} keyword={keyword} onSlug={onSlug} note={slugNote} />
          {readImport && editor && canEdit && !conflict && doc === initialDoc.current && <div className="mb-4">{bringIn && <BringIn url={bringIn} onImport={importPage} />}<ImportPageDialog onImport={importPage} /></div>}
          <Draft editor={editor} />
        </div>
      </div>

      {past.open && !(narrow && past.picked) && (
        <aside aria-label="History" className={narrow ? 'fixed inset-y-0 right-0 z-40 flex w-[min(384px,100vw)] flex-col gap-2 bg-background p-2 shadow-2xl' : 'flex w-[368px] flex-none flex-col gap-2'}>
          <HistoryPanel state={past} now={{ score: result?.score ?? null, words: result?.words ?? draft.words }} narrow={narrow} onClose={closeHistory} />
        </aside>
      )}
      {past.open && narrow && !past.picked && <div className="fixed inset-0 z-30 bg-black/50" onClick={closeHistory} aria-hidden="true" />}
      {shown && !past.open && narrow && <div className="fixed inset-0 z-30 bg-black/50" onClick={closeDrawer} aria-hidden="true" />}
      {shown && !past.open && (
        <aside
          aria-label={side === 'properties' ? 'Publishing' : 'Brief'}
          // With a view open in the brief, Escape anywhere in the drawer goes back one step first; pressed in
          // the panel, the panel does that itself. An editor in the drawer (the writer's brief) marks every
          // Escape handled, so its mark does not count here.
          onKeyDown={narrow ? (e) => {
            if (e.key !== 'Escape') return
            // A box over the view, such as the link's address, closes by itself first.
            if (document.querySelector('[data-closes-first]')) return
            const view = e.currentTarget.querySelector('[data-view-open]')
            if (view) {
              if (!(e.target instanceof Node && view.contains(e.target))) {
                e.preventDefault()
                view.querySelector<HTMLButtonElement>('button[aria-label="Back"]')?.click()
              }
              return
            }
            if (!e.defaultPrevented || (e.target instanceof Element && e.target.closest('.ProseMirror'))) { e.preventDefault(); closeDrawer() }
          } : undefined}
          className={narrow ? 'fixed inset-y-0 right-0 z-40 flex w-[min(384px,100vw)] flex-col gap-2 bg-background p-2 shadow-2xl' : 'flex w-[368px] flex-none flex-col gap-2'}
        >
          <div className="flex h-12 flex-none items-center gap-1 px-1">
            {hasProperties ? (
              <div role="group" aria-label="Show in the side panel" className="flex rounded-[10px] bg-muted p-0.5">
                {(['brief', 'properties'] as const).map((view) => (
                  <button key={view} type="button" aria-pressed={side === view} onClick={() => pickSide(view)} className="h-7 rounded-lg px-3 text-[13.5px] font-semibold text-muted-foreground aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm">{view === 'brief' ? 'Brief' : 'Publishing'}</button>
                ))}
              </div>
            ) : <span className="font-semibold">Brief</span>}
            <button ref={closer} aria-label="Hide brief" title="Hide brief" onClick={() => (narrow ? closeDrawer() : setPanel(false))} className="ml-auto grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"><PanelRight className="size-[18px]" /></button>
            <BriefExportContext.Provider value={makeBrief}>{actions ?? <BriefMore built={brief.fetchedAt} />}</BriefExportContext.Provider>
          </div>
          {side === 'properties'
            ? <PropertiesPane brief={brief} meta={meta} slug={slug} keyword={keyword} host={host} siteName={siteName} doc={doc} addresses={addresses} value={props} editable={canEdit && !conflict && !importSaving} onChange={(patch) => onProps({ ...current.current.props, ...patch })} upload={choosesImages ?? undefined} onJump={toSeoFields}>
                {wordpress && <WordPressSection state={sendState} manages={wordpress.manages} slug={slug} editable={canEdit && !conflict && !importSaving} onSlug={onSlug} />}
              </PropertiesPane>
            : <>
          <BriefPanel writer={writerBrief && { editor: writer, canEdit: canEditBrief, saving: saveText[writerSave.state], frozen: writerConflict, revision: writerSave.revision(), readAs: writerBrief.readAs, asked: writerAsked, answered: () => setWriterAsked(false) }} brief={brief} result={result} readiness={scored?.readiness ?? null} target={target} footer={footer} pages={pages} edit={edit} links={linking.control} onShowLink={narrow ? showLink : undefined} start={narrow && backToLinks && linking.control ? 'links' : undefined} addHeading={canEdit && !conflict ? addHeading : undefined} showTerm={stepTerm} ai={{
            score: scored?.ai ?? null, check: aiCheck.check, pages: aiCheck.pages, weights: aiCheck.weights,
            stale: outOfDate(aiInput, aiCheck.check, autosave.revision(), autosave.state !== 'saved'),
            progress: aiCheck.progress, error: aiCheck.error, run: conflict ? undefined : aiCheck.run,
            choose: factChoices.choose, choiceError: factChoices.error || ignoredFacts.error, choices: factChoices.choices,
            ignored: ignoredFacts.ignored, ignore: ignoredFacts.ignore, canRebuild: Boolean(pages),
          }} />
            </>}
        </aside>
      )}
    </div>
  )
}

/** What someone who can only read sees while the pages are chosen. */
export const CHOOSING = 'The pages for this brief are still being chosen'

/**
 * How often to ask about a brief again, in ms. While it is searched or built, often. While someone
 * else chooses its pages, which can take as long as they like, now and then. Null once it is settled.
 */
export function askAgain(status: string, choosesPages: boolean): number | null {
  if (status === 'queued' || status === 'building') return 2000
  return status === 'choosing' && !choosesPages ? 10_000 : null
}

/** What the editor's place shows while a brief is still being built, or could not be. */
export function BuildState({ keyword, status, progress, error, children, below }: { keyword: string; status: string; progress: string; error: string; children?: ReactNode; /** What can be set meanwhile, under the progress. */ below?: ReactNode }) {
  const failed = status === 'failed'
  useTitle(keyword)
  return (
    <div className={`card h-full overflow-y-auto p-8 max-sm:px-4 ${below ? '' : 'grid place-items-center'}`}>
      <div className={`mx-auto w-full max-w-[460px] text-center ${below ? 'pt-6 max-sm:pt-2' : ''}`}>
        <h1 className="text-[20px] font-bold tracking-[-0.02em]">{keyword}</h1>
        {failed ? (
          <>
            <p role="alert" className="mt-3 rounded-[10px] bg-(--over-bg) px-3.5 py-2.5 text-(--over-fg)">{error || 'Something went wrong building this brief.'}</p>
            <div className="mt-5 flex justify-center gap-2">{children}</div>
          </>
        ) : (
          <>
            {/* Built, but still waiting for something typed here to be saved. */}
            {status !== 'ready' && (
              <>
                <p className="mt-2 text-muted-foreground">Building the brief from the pages that rank. This takes about two minutes, and you can leave this screen.</p>
                <div className="mx-auto mt-6 h-1.5 w-56 overflow-hidden rounded-full bg-track"><div className="h-full w-1/3 animate-[slide_1.4s_ease-in-out_infinite] rounded-full bg-(--brand)" /></div>
              </>
            )}
            <p className="mt-4 break-words font-medium" role="status">{progress || 'Waiting to start'}…</p>
          </>
        )}
      </div>
      {below}
    </div>
  )
}
