import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Brief, Readiness, Result } from '@openoptimize/scorer'
import { ArrowLeft, ChevronDown, ChevronRight, ChevronUp, Table2 } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { addedIn, pts, termHint, withoutAdded } from '@/lib/format'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { useEditorState } from '@tiptap/react'
import { useTicker } from '@/score/useScore'
import { useGoogleNote } from '@/lib/google'
import { markRead, readRevision } from '@/lib/brief-read'
import { isBlank } from '@/lib/writer-brief'
import { outlineOf } from '@/lib/outline'
import { OutlinePanel, type AddHeading } from './Outline'
import { PagesPanel } from './Pages'
import { CompareView } from './Compare'
import { compareSummary } from '@/lib/compare'
import { AiScoreEvidence, type AiControl } from './AiScore'
import { LinksView } from './Links'
import { linksSummary, type LinksControl } from '@/lib/links'
import { aiSummary } from '@/lib/ai-score'
import type { TargetChange } from '@/lib/targets'
import { WriterBriefView, type WriterBriefPanel } from './WriterBrief'
import { ReadabilityEvidence, readabilitySummary } from './Readability'
import { Explained, rangeText, ScoreEvidence, TermEvidence, tierLabel, tiers, type ScoredTerm } from './Evidence'
import { KeywordEvidence, KeywordRows } from './Keywords'
import { EntityEvidence, EntityList, type Sort } from './Entities'
import { MAX_TERM } from './LeftOut'
import { TermsDialog } from './TermsTable'
import { keywordTermIds, targetKeywords } from '@/lib/keywords'
import { entitiesOf, entityOf } from '@/lib/entities'

// A term's ID can be any slug, "ai" or "pages" included, so an open term is kept apart from the panel's own views.
const TERM = 'term:'
// A target keyword is opened by its place in the list, an entity by the builder's name for it.
const KEYWORD = 'keyword:'
const ENTITY = 'entity:'
// What opened a view, when that was a row of the All terms table.
const TABLE = 'all-terms'
// The panel's own views. Anything else open is a term, a keyword or an entity, which a rebuild can take away.
const VIEWS = ['writer', 'score', 'ai', 'entities', 'pages', 'outline', 'links', 'compare', 'readability']
// What sits over a view and closes before it on Escape.
const OVER = '[data-explains], [data-closes-first]'
const PILL = 'relative inline-flex h-7 items-center gap-1.5 rounded-full border px-2 text-[12.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground'
const TABS = [
  ['all', 'All', 'Every term. All of them count in the score.'],
  ['nlp', 'NLP', 'Terms Google NLP also recognizes on the ranking pages.'],
  ['other', 'Other', 'Phrases the ranking pages share that are uncommon in everyday English.'],
] as const
type Tab = (typeof TABS)[number][0]

const covered = (list: ScoredTerm[]) => list.filter((t) => t.status === 'ok' || t.status === 'over').length

/** The score, what to do next and every term, each one click from its working. */
/** `added` and `unticked` are new addresses: those to read, and those only to list. */
export type PagesControl = { error: string; rebuild: (urls: string[], added: string[], unticked: string[]) => Promise<void> }
/** `added` is the terms the person typed in. `set` sends the full state: the terms left out and the terms added. */
export type TermsControl = { added: string[]; set: (off: string[], added: string[]) => Promise<void>; setTargets?: (change: TargetChange) => Promise<void> }

/** Shows a term's uses in the draft and steps through them; `null` stops. Says which use is current. */
export type ShowTerm = (id: string | null, step: -1 | 0 | 1) => { at: number; of: number }

/** One score in the panel's head: its name, the number out of 100, one line on where it stands, and a bar. */
function ScoreCard({ opens, name, score, shown, numberLabel, label, line, good, mark, onOpen }: { opens: string; name: string; score: number | null; shown: ReactNode; numberLabel?: string; label?: string; line: string; good?: boolean; mark?: number; onOpen: () => void }) {
  return (
    <button data-opens={opens} onClick={onOpen} aria-label={label} className="min-w-0 rounded-[10px] bg-muted px-3.5 py-3 text-left hover:bg-accent">
      <span className="flex items-center justify-between gap-1 text-[12.5px] font-medium text-muted-foreground"><span className="truncate">{name}</span><ChevronRight className="size-3.5 flex-none" aria-hidden /></span>
      <span className="mt-2 flex items-end gap-1.5">
        <span className="text-[34px] font-bold leading-[0.85] tracking-[-0.04em] tabular-nums" style={{ fontFamily: 'var(--num-font)' }} aria-label={numberLabel}>{shown}</span>
        <span className="pb-px text-muted-foreground">of 100</span>
      </span>
      <span className="mt-2 block truncate text-[12.5px] text-muted-foreground" title={line}>{line}</span>
      <span className="relative mt-2.5 block h-2 rounded-full bg-track">
        <span className="block h-full rounded-full transition-[width] duration-300" style={{ width: `${score ?? 0}%`, background: good ? 'var(--good)' : 'var(--foreground)' }} />
        {mark !== undefined && <span className="absolute -top-1 h-4 w-[3px] rounded-full bg-(--brand)" style={{ left: `calc(${mark}% - 1.5px)` }} />}
      </span>
    </button>
  )
}

export function BriefPanel({ brief, result, readiness, target, footer, pages, edit, addHeading, showTerm, ai, writer, links, onShowLink, start }: { links?: LinksControl; /** Set where the panel covers the draft: takes it away. */ onShowLink?: () => void; /** The view to open on. */ start?: string; brief: Brief; result: Result | null; readiness?: Readiness | null; target: number; footer?: ReactNode; pages?: PagesControl; edit?: TermsControl; addHeading?: AddHeading; showTerm?: ShowTerm; ai?: AiControl; writer?: WriterBriefPanel }) {
  // The views opened one from another, the last one showing: the entity list, then a word in it.
  const [stack, setStack] = useState<string[]>(start ? [start] : [])
  const open = stack.at(-1) ?? null
  const openNow = useRef(open)
  openNow.current = open
  const google = useGoogleNote(brief)
  // Keyboard focus follows the panel: opening a view moves it to Back, and going back returns it to
  // what opened the view, found again by its `data-opens` key because the list is drawn anew.
  const panel = useRef<HTMLDivElement>(null)
  const backButton = useRef<HTMLButtonElement>(null)
  // What opened each view in the stack, and the one to return to once a view has closed.
  const openers = useRef<(string | null)[]>(start ? [start] : [])
  const returnTo = useRef<string | null | undefined>(undefined)
  // Safari does not focus a button on click, so the click itself says what opened a view.
  const pressed = useRef<HTMLElement | null>(null)
  const openerNow = () => {
    const from = pressed.current ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)
    pressed.current = null
    return from && panel.current?.contains(from) ? (from.closest<HTMLElement>('[data-opens]')?.dataset.opens ?? null) : null
  }
  // The writer's brief opened by itself: nobody pressed a row, so going back goes to its button.
  const byItself = useRef(false)
  const setOpen = (view: string | null) => {
    byItself.current = false
    if (view === null) {
      // Closing every view returns to the row in the list that opened the first.
      if (openers.current.length) returnTo.current = openers.current[0] ?? null
      openers.current = []
    } else openers.current = [openerNow()]
    setStack(view === null ? [] : [view])
  }
  /** Opens a view from inside another, so Back returns to the one it came from. */
  const push = (view: string) => {
    openers.current.push(openerNow())
    setStack((views) => [...views, view])
  }
  const back = () => {
    if (!openers.current.length) return
    returnTo.current = openers.current.pop() ?? (byItself.current ? 'writer' : null)
    // A term opened from the table goes back to the table, to check the next one. Once this key press
    // is over: the table would take the same Escape as its own and close again.
    if (returnTo.current === TABLE) window.setTimeout(() => setTable(true))
    byItself.current = false
    setStack((views) => views.slice(0, -1))
  }
  const [table, setTable] = useState(false)
  // The panel row that has focus. It can go from under it: a Do next row once the draft is scored
  // again, or a term whose removal is answered after its view has closed.
  const onRow = useRef<HTMLElement | null>(null)
  const listSwitch = () => panel.current?.querySelector<HTMLElement>('.brief-filter [aria-pressed="true"], .brief-filter [role="switch"]')
  useEffect(() => {
    // Once focus is anywhere else, or a click lands outside the panel, a later removal is none of its business.
    const focused = (e: FocusEvent) => {
      const row = e.target instanceof Element ? e.target.closest<HTMLElement>('[data-opens]') : null
      onRow.current = row && panel.current?.contains(row) ? row : null
    }
    // A swipe or click inside the panel is not leaving it.
    const pressedDown = (e: PointerEvent) => { if (!(e.target instanceof Node && panel.current?.contains(e.target))) onRow.current = null }
    document.addEventListener('focusin', focused)
    document.addEventListener('pointerdown', pressedDown)
    return () => {
      document.removeEventListener('focusin', focused)
      document.removeEventListener('pointerdown', pressedDown)
    }
  }, [])
  useEffect(() => {
    if (open !== null || !onRow.current || onRow.current.isConnected) return
    onRow.current = null
    const active = document.activeElement
    if (!active || active === document.body) listSwitch()?.focus()
  })
  const scored = Boolean(result)
  useEffect(() => {
    // Gone back before the first score: the row to return to is not there until it comes.
    if (returnTo.current !== undefined && !panel.current) return
    const key = returnTo.current
    returnTo.current = undefined
    if (key === undefined) {
      if (open !== null && openers.current.at(-1) != null) backButton.current?.focus()
      return
    }
    const active = document.activeElement
    if (key === null || (active && active !== document.body && !panel.current?.contains(active))) return
    // The opener can be gone (a term just left out), so fall back to Back, or in the list to its tabs.
    const row = panel.current?.querySelector<HTMLElement>(`[data-opens="${CSS.escape(key)}"]`)
    ;(row ?? (open === null ? listSwitch() : backButton.current))?.focus()
  }, [stack, scored])
  const writerEditor = writer?.editor ?? null
  const writerBlank = useEditorState({ editor: writerEditor, selector: ({ editor: e }) => (e ? isBlank(e.getJSON()) : true) }) ?? true
  // A reader with nothing to read has no button for it.
  const hasWriter = Boolean(writer && writerEditor && (writer.canEdit || !writerBlank))
  // Before the panel is painted, so the scores do not flash past first.
  useLayoutEffect(() => {
    if (!writer?.asked || !hasWriter) return
    setOpen('writer')
    byItself.current = true
    writer.answered()
  }, [writer?.asked, hasWriter])
  // Where the outline can put lines, for people who may change the instructions. Blank instructions
  // count as read before the first line goes in, so a person's own addition is not marked as news.
  const coverInto = writer?.canEdit && writerEditor
    ? { editor: writerEditor, frozen: writer.frozen, adding: () => { if (writerBlank) markRead(writer.readAs, writer.revision) } }
    : undefined
  useEffect(() => {
    if (open === 'writer' && writer) markRead(writer.readAs, writer.revision)
  }, [open, writer?.readAs, writer?.revision])
  const [place, setPlace] = useState({ at: 0, of: 0 })
  // Opening a term shows where it is used in the draft; leaving it clears the marks.
  const keywords = useMemo(() => targetKeywords(brief), [brief])
  const keyword = open?.startsWith(KEYWORD) ? keywords[Number(open.slice(KEYWORD.length))] : undefined
  const openTerm = keyword ? (keyword.term?.id ?? null) : open?.startsWith(TERM) && brief.terms.some((t) => TERM + t.id === open) ? open.slice(TERM.length) : null
  useEffect(() => {
    if (!showTerm || !openTerm) return
    setPlace(showTerm(openTerm, 0))
    return () => { showTerm(null, 0) }
  }, [showTerm, openTerm])
  // Which terms to list, and whether to list only those still to do: two choices, kept apart (decision 0079).
  const [tab, setTab] = useState<Tab>('all')
  const [todo, setTodo] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  // The tabs share one scroller, so each starts at its top.
  useEffect(() => { if (list.current) list.current.scrollTop = 0 }, [tab])
  const entities = useMemo(() => entitiesOf(brief), [brief])
  // Kept here so the list comes back in the order it was left in.
  const [entitySort, setEntitySort] = useState<Sort>('pages')
  const shown = useTicker(result?.score ?? 0)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const [adding, setAdding] = useState('')
  const off = (brief.off ?? []).map((t) => t.term)
  const outline = useMemo(() => outlineOf(brief), [brief])

  const outlineQuestions = outline.searched.length + outline.asked.length
  const outlineHeadings = outline.pages.reduce((n, p) => n + p.headings.length, 0)

  const change = async (nextOff: string[], nextAdded: string[]) => {
    if (!edit || busy) return false
    const from = open
    setBusy(true)
    setFailed('')
    try {
      await edit.set(nextOff, nextAdded)
      // Closes the view that asked, not one opened while the answer was on its way: someone may be typing in it.
      if (openNow.current === from) setOpen(null)
      setAdding('')
      return true
    } catch (err) {
      setFailed(err instanceof ApiError ? err.message : 'Couldn’t save that change. Try again.')
      return false
    } finally {
      setBusy(false)
    }
  }

  const terms = useMemo<ScoredTerm[]>(() => {
    if (!result) return []
    const byId = new Map(result.terms.map((t) => [t.id, t]))
    return brief.terms.flatMap((t) => {
      const r = byId.get(t.id)
      return r ? [{ ...t, ...r }] : []
    })
  }, [brief, result])

  useEffect(() => {
    // The panel answers an Escape pressed inside it, a step at a time; this one is for a key pressed anywhere else.
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !e.isComposing && !e.defaultPrevented && !document.querySelector(OVER)) back() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const term = keyword ? terms.find((t) => t.id === keyword.term?.id) : terms.find((t) => TERM + t.id === open)
  const entity = open?.startsWith(ENTITY) ? entities.find((e) => ENTITY + e.id === open) : undefined
  // A brief rebuilt under an open view can take its term or entity away: step back rather than show another view under its name.
  const gone = Boolean(result) && open !== null && (open === 'links' ? !links : !VIEWS.includes(open)) && !entity && !keyword && !brief.terms.some((t) => TERM + t.id === open)
  useEffect(() => { if (gone) back() })

  // One frame for every state of the panel, so a view stays as it is when the first score arrives.
  const frame = (children: ReactNode) => (
    <div
      ref={panel}
      className="card brief-panel flex min-h-0 flex-1 flex-col overflow-hidden"
      data-view-open={open ? '' : undefined}
      // Escape inside an open view goes back one step; the drawer around the panel closes only on the next.
      // An explanation opened by hovering is closed first, wherever the focus is.
      // Escape while composing, in Japanese for one, cancels the composition.
      onKeyDown={(e) => { if (e.key === 'Escape' && open && !e.nativeEvent.isComposing) { e.preventDefault(); if (!document.querySelector(OVER)) back() } }}
      onClickCapture={(e) => { pressed.current = e.target instanceof HTMLElement ? e.target : null }}
      onClick={() => { pressed.current = null }}
    >
      {children}
    </div>
  )
  const bar = (name: string, note?: ReactNode) => (
    <div className="flex h-12 flex-none items-center gap-2 border-b px-3">
      <button ref={backButton} onClick={back} aria-label="Back" className="grid size-8 flex-none place-items-center rounded-lg border hover:bg-accent"><ArrowLeft className="size-4" /></button>
      <span className="flex-none font-semibold">{name}</span>
      {note}
      <kbd className="ml-auto">Esc</kbd>
    </div>
  )
  // The writer's brief needs no score, so it shows while the draft is still being scored.
  if (open === 'writer' && writer && writerEditor) {
    return frame(
      <>
        {bar('Instructions', <span className="min-w-0 truncate text-[12px] text-muted-foreground" role="status">{writer.canEdit ? writer.saving : 'View only'} · not scored</span>)}
        <WriterBriefView editor={writerEditor} canEdit={writer.canEdit} />
      </>,
    )
  }
  if (!result) return <div className="card grid min-h-0 flex-1 place-items-center text-muted-foreground">Scoring…</div>
  // The target keywords are listed above the terms, so the terms list is the coverage terms alone.
  const keywordIds = keywordTermIds(keywords)
  const coverage = terms.filter((t) => !keywordIds.has(t.id))
  // Tabs only when Google recognized some of the terms: a brief built without a Google key has one list.
  const nlpIds = new Set(entities.flatMap((e) => (e.term ? [e.term] : [])))
  const nlp = coverage.filter((t) => nlpIds.has(t.id))
  const tabbed = entities.length > 0
  const inTab = !tabbed || tab === 'all' ? coverage : tab === 'nlp' ? nlp : coverage.filter((t) => !nlpIds.has(t.id))
  const tabCount = { all: coverage.length, nlp: nlp.length, other: coverage.length - nlp.length }
  const met = result.score >= target
  const read = brief.competitors.filter((c) => !c.excluded).length
  const own = brief.competitors.filter((c) => !c.excluded && c.added).length
  // A word in Google's list opens as what it is here: a target keyword, a term, or a word that is neither.
  const openEntity = (e: { id: string; term?: string }) => {
    const at = keywords.findIndex((k) => e.term !== undefined && k.term?.id === e.term)
    push(at >= 0 ? KEYWORD + at : e.term && terms.some((t) => t.id === e.term) ? TERM + e.term : ENTITY + e.id)
  }
  const openFromTable = (id: string) => {
    const at = keywords.findIndex((k) => k.term?.id === id)
    setTable(false)
    setStack([at >= 0 ? KEYWORD + at : TERM + id])
    openers.current = [TABLE]
  }
  const todoSwitch = (
    <button type="button" role="switch" aria-checked={todo} aria-label="To do only" title="Show only the terms still to do" onClick={() => setTodo(!todo)} className="ml-auto flex flex-none items-center gap-2 text-[12.5px] font-medium text-muted-foreground">
      To do<span className="toggle" />
    </button>
  )
  const unread = Boolean(writer) && !writerBlank && readRevision(writer!.readAs) !== writer!.revision
  const contentLine = met ? 'Target reached' : `${target - result.score} to reach ${target}`
  const title = entity ? 'Entity' : keyword ? 'Target keyword' : term ? 'Term' : open === 'entities' ? 'Entities' : open === 'pages' ? 'Pages' : open === 'outline' ? 'Outline' : open === 'ai' ? 'AI search score' : open === 'readability' ? 'Readability' : open === 'compare' ? 'Compare' : open === 'links' ? 'Links' : 'Content score'

  return frame(
    <>
      <TermsDialog open={table} onOpenChange={setTable} brief={brief} terms={terms} openTerm={openFromTable} focusAfter={(opened) => (opened ? backButton.current : panel.current?.querySelector<HTMLElement>(`[data-opens="${TABLE}"]`) ?? null)}
        leftOut={edit && { busy, error: failed, note: google?.text, add: async (words) => { const done = await change(off, [...edit.added, ...words]); if (done) setTable(false); return done }, useAgain: (t) => change(off.filter((o) => o !== t), edit.added) }} />
      {open ? (
        <>
          {bar(title, open === 'links' ? <span className="text-[12px] text-muted-foreground">not scored</span> : undefined)}
          {/* Each view starts at its top: the scroller is not shared between them. It is `relative` so text for screen
              readers only, which is taken out of the flow, stays inside it and cannot make the page itself taller. */}
          <div key={open} className="relative min-h-0 flex-1 overflow-y-auto p-5">
            {term && showTerm && (
              <div className="mb-4 flex h-9 items-center gap-1 rounded-[10px] bg-muted pr-1 pl-3.5">
                <span role="status">{term.count === 0 ? 'Not in your draft yet' : `Showing use ${Math.min(Math.max(place.at, 1), term.count)} of ${term.count}`}</span>
                <button className="tool ml-auto" aria-label="Previous use" title="Previous use" disabled={term.count < 2} onClick={() => setPlace(showTerm(term.id, -1))}><ChevronUp className="size-4" /></button>
                <button className="tool" aria-label="Next use" title="Next use" disabled={term.count < 2} onClick={() => setPlace(showTerm(term.id, 1))}><ChevronDown className="size-4" /></button>
              </div>
            )}
            {entity ? <EntityEvidence brief={brief} entity={entity} busy={busy} failed={failed} add={edit ? () => void change(off, [...edit.added, entity.name]) : undefined} />
              : keyword ? <KeywordEvidence brief={brief} result={result} keyword={keyword} terms={terms} entity={keyword.term ? entityOf(entities, keyword.term) : undefined} canEdit={Boolean(edit)} openTerm={(id) => push(TERM + id)} />
              : term ? <TermEvidence brief={brief} term={term} entity={entityOf(entities, term)} />
              : open === 'entities' ? <EntityList brief={brief} entities={entities} sort={entitySort} setSort={setEntitySort} open={openEntity} />
              : open === 'pages' && pages ? <PagesPanel brief={brief} error={pages.error} rebuild={pages.rebuild} />
              : open === 'outline' ? <OutlinePanel brief={brief} add={addHeading} instructions={coverInto} />
              : open === 'compare' ? <CompareView brief={brief} result={result} setTargets={edit?.setTargets} />
              : open === 'links' && links ? <LinksView l={links} onShow={onShowLink} />
              : open === 'ai' && ai ? <AiScoreEvidence brief={brief} control={ai} tips={readiness ?? null} />
              : open === 'readability' && result.reading ? <ReadabilityEvidence brief={brief} reading={result.reading} />
                : <ScoreEvidence brief={brief} result={result} target={target} canChange={Boolean(edit)} />}
            {term && edit && (
              <div className="mt-5 flex flex-wrap items-center gap-2">
                <button className="btn" disabled={busy} title="Stops scoring this term" onClick={() => void change([...off, term.term], edit.added)}>Exclude term</button>
                {addedIn(term, edit.added).length > 0 && <button className="btn" disabled={busy} title="Rebuilds the brief without it" onClick={() => void change(off, withoutAdded(term, edit.added))}>Remove added term</button>}
                {failed && <span className="text-[12.5px] text-over" role="alert">{failed}</span>}
                {google && addedIn(term, edit.added).length > 0 && <p className="w-full text-[12.5px] text-muted-foreground">{google.text}</p>}
              </div>
            )}
          </div>
        </>
      ) : (
        <div className="brief-body flex min-h-0 flex-1 flex-col overflow-hidden">
          {/* The two scores side by side, each opening its own working (decision 0080). */}
          <div className="m-2 grid flex-none gap-2" style={ai?.score ? { gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' } : undefined}>
            <ScoreCard opens="score" name="Content score" score={result.score} shown={shown} numberLabel={`Score ${result.score} of 100`} label={`Content score: ${result.score} of 100. ${contentLine}`} line={contentLine} good={met} mark={target} onOpen={() => setOpen('score')} />
            {ai?.score && (() => {
              const { score } = ai.score
              // "Needs a new check" only where a check can be run and would give a score: not on a share link, nor with too few facts.
              const canCheck = Boolean(ai.run) && (ai.score.why === null || ai.score.why === 'unchecked')
              const line = ai.progress ?? (ai.stale && canCheck ? 'Needs a new check' : aiSummary(ai.score, readiness ?? null, ai.ignored))
              return <ScoreCard opens="ai" name="AI search score" score={score} shown={score ?? '–'} label={`AI search score: ${score === null ? '' : `${score} of 100. `}${line}`} line={line} onOpen={() => setOpen('ai')} />
            })()}
          </div>

          <TooltipProvider delay={300}>
            <nav className="flex flex-none flex-wrap gap-1 px-4 pb-1" aria-label="More in this brief">
              {[
                ...(writer && hasWriter ? [{ key: 'writer', label: 'Instructions', summary: unread ? 'Changed since you read them' : writerBlank ? 'Nothing written yet' : 'What the writer was asked for', changed: unread }] : []),
                { key: 'outline', label: 'Outline', summary: `${outlineQuestions} ${outlineQuestions === 1 ? 'question' : 'questions'} · ${outline.kept ? `${outlineHeadings} ${outlineHeadings === 1 ? 'heading' : 'headings'}` : 'rebuild for headings'}` },
                ...(pages ? [{ key: 'pages', label: 'Pages', summary: pages.error ? 'Last rebuild did not work' : `${read} of ${brief.competitors.length} read${own ? `, ${own} added by you` : ''}`, alert: Boolean(pages.error) }] : []),
                ...(links ? [{ key: 'links', label: 'Links', summary: linksSummary(links), alert: Boolean(links.failed) }] : []),
                { key: 'compare', label: 'Compare', summary: compareSummary(brief, result) },
                ...(result.reading ? [{ key: 'readability', label: 'Readability', summary: readabilitySummary(result.reading, brief) }] : []),
              ].map((link: { key: string; label: string; summary: string; alert?: boolean; changed?: boolean }) => (
                <Tooltip key={link.key}>
                  <TooltipTrigger className={PILL} data-opens={link.key} aria-label={`${link.label}: ${link.summary}`} onClick={() => setOpen(link.key)}>
                    {link.alert && <span className="ev-dot" data-pass="false" />}{/* On the corner, so it takes none of the row's width. */link.changed && <span className="absolute -top-px right-1 size-2 rounded-full bg-(--brand) ring-2 ring-(--panel)" />}{link.label}
                  </TooltipTrigger>
                  <TooltipContent side="bottom">{link.summary}</TooltipContent>
                </Tooltip>
              ))}
            </nav>
          </TooltipProvider>

          <KeywordRows keywords={keywords} terms={terms} open={(i) => setOpen(KEYWORD + i)} />

          {result.actions.length > 0 && (
            <div className="flex-none px-4 pb-2.5 pt-2">
              <h2 className="text-[12.5px] font-medium text-muted-foreground">Do next</h2>
              <ul className="mt-1">
                {result.actions.slice(0, 3).map((a) => (
                  <li key={a.id}>
                    <button data-opens={`do:${a.id}`} onClick={() => setOpen(a.termId ? TERM + a.termId : 'score')} title={a.detail} className="-mx-2 flex h-8 w-[calc(100%+1rem)] items-center gap-2.5 rounded-lg px-2 text-left hover:bg-muted">
                      <span className="min-w-0 flex-1 truncate font-medium">{a.text}</span>
                      <span className="rounded-full bg-(--ok-bg) px-2 py-px text-[12px] font-semibold tabular-nums text-(--ok-fg)">{pts(a.gain)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <TooltipProvider delay={300}>
          <div className="brief-filter flex-none border-t px-4 py-2.5">
            <div className="flex min-h-8 items-center gap-2">
              <h2 className="text-[15px] font-semibold">
                {tabbed ? <Explained label="Terms">{TABS.map(([key, name, about]) => <span key={key} className="block"><b className="font-semibold">{name}.</b> {about}</span>)}</Explained> : 'Terms'}
              </h2>
              <span className="min-w-0 truncate text-[12.5px] tabular-nums text-muted-foreground">{covered(coverage)} of {coverage.length} covered</span>
              {!tabbed && todoSwitch}
              <button type="button" data-opens={TABLE} aria-haspopup="dialog" aria-label="All terms" title="See all terms in a table" className={`tool -mr-1.5 flex-none ${tabbed ? 'ml-auto' : ''}`} onClick={() => setTable(true)}><Table2 className="size-4" /></button>
            </div>
            {tabbed && (
              <div className="mt-1.5 flex items-center gap-2">
                <div className="seg" role="group" aria-label="Which terms">
                  {TABS.map(([key, name, about]) => (
                    <Tooltip key={key}>
                      <TooltipTrigger aria-pressed={tab === key} aria-label={`${name}, ${tabCount[key]} ${tabCount[key] === 1 ? 'term' : 'terms'}`} onClick={() => setTab(key)}>{name} <span className="font-normal tabular-nums opacity-70">{tabCount[key]}</span></TooltipTrigger>
                      <TooltipContent>{about}</TooltipContent>
                    </Tooltip>
                  ))}
                </div>
                {todoSwitch}
              </div>
            )}
          </div>
          <div ref={list} className="brief-terms min-h-0 flex-1 overflow-y-auto px-4 pb-6">
            {tabbed && tab === 'nlp' && (
              <p className="mt-2.5"><button data-opens="entities" className="text-[12.5px] font-medium underline underline-offset-2 hover:text-foreground" onClick={() => setOpen('entities')}>View all {entities.length} {entities.length === 1 ? 'entity' : 'entities'}</button></p>
            )}
            {tiers.map((tier) => {
              const all = inTab.filter((t) => t.tier === tier)
              const list = todo ? all.filter((t) => t.status !== 'ok') : all
              if (all.length === 0) return null
              return (
                <section key={tier} className="mt-3">
                  <h3 className="flex items-baseline justify-between text-[12.5px] font-medium">{tierLabel[tier]}<span className="font-normal tabular-nums text-muted-foreground">{covered(all)} of {all.length}</span></h3>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {list.map((t) => (
                      <Tooltip key={t.id}>
                        <TooltipTrigger className="tag" data-opens={`term:${t.id}`} data-status={t.status} aria-label={`${t.term}. ${termHint(t)}`} onClick={() => setOpen(TERM + t.id)}>{t.term}<b>{t.count}/{rangeText(t)}</b></TooltipTrigger>
                        <TooltipContent>{termHint(t)}</TooltipContent>
                      </Tooltip>
                    ))}
                    {list.length === 0 && <span className="text-[12.5px] text-muted-foreground">All in range.</span>}
                  </div>
                </section>
              )
            })}
            {inTab.length === 0 && <p className="mt-3 text-[12.5px] text-muted-foreground">{tab !== 'nlp' ? 'No terms here.' : entities.some((e) => e.term && keywordIds.has(e.term)) ? 'Google NLP recognized your target keywords and none of the other terms.' : 'Google NLP recognized none of the terms.'}</p>}
            {edit && (
              <>
                {brief.off && brief.off.length > 0 && (
                  <section className="mt-4">
                    <h3 className="flex items-baseline justify-between text-[12.5px] font-medium">Excluded<span className="font-normal text-muted-foreground">not scored</span></h3>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {brief.off.map((t) => (
                        <button key={t.id} className="tag" disabled={busy} title="Use this term again" aria-label={`${t.term}. Excluded. Use this term again.`} onClick={() => void change(off.filter((o) => o !== t.term), edit.added)}>{t.term}<b>+</b></button>
                      ))}
                    </div>
                  </section>
                )}
                <form className="mt-5" onSubmit={(e) => { e.preventDefault(); if (adding.trim()) void change(off, [...edit.added, adding]) }}>
                  <div className="box flex items-center gap-2 px-3 py-1.5 has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-ring">
                    <input aria-label="Add a term" aria-describedby="add-term-hint" value={adding} maxLength={MAX_TERM} onChange={(e) => setAdding(e.target.value)} placeholder="Add a term" className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground" />
                    <button className="btn h-7! px-2.5! text-[12.5px]" disabled={busy || !adding.trim()}>Add</button>
                  </div>
                  <p id="add-term-hint" className="mt-1.5 text-[12.5px] text-muted-foreground">{failed && !open ? <span className="text-over" role="alert">{failed}</span> : 'Adding a term rebuilds the brief from the same pages. No new search.'}{google && ` ${google.text}`}</p>
                </form>
              </>
            )}
            {footer}
          </div>
          </TooltipProvider>
        </div>
      )}
    </>,
  )
}
