import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Brief, Readiness, Result } from '@openoptimize/scorer'
import { ArrowLeft, ChevronDown, ChevronUp } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { addedIn, pct, pts, termHint, withoutAdded } from '@/lib/format'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { useTicker } from '@/score/useScore'
import { useGoogleNote } from '@/lib/google'
import { outlineOf } from '@/lib/outline'
import { OutlinePanel, type AddHeading } from './Outline'
import { PagesPanel } from './Pages'
import { adviceSummary, ReadinessEvidence } from './Readiness'
import { ReadabilityEvidence, readabilitySummary, withinRange } from './Readability'
import { FactsEvidence, type FactsControl } from './Facts'
import { factsOf, tickedSummary } from '@/lib/facts'
import { rangeText, ScoreEvidence, TermEvidence, tierLabel, tiers, type ScoredTerm } from './Evidence'
import { KeywordsList } from './Keywords'
import { keywordTermIds, targetKeywords } from '@/lib/keywords'

// A term's ID can be any slug, "readiness" or "pages" included, so an open term is kept apart from the panel's own views.
const TERM = 'term:'

const covered = (list: ScoredTerm[]) => list.filter((t) => t.status === 'ok' || t.status === 'over').length

/** The score, what to do next and every term, each one click from its working. */
export type PagesControl = { error: string; rebuild: (urls: string[]) => Promise<void> }
/** `added` is the terms the person typed in. `set` sends the full state: the terms left out and the terms added. */
export type TermsControl = { added: string[]; set: (off: string[], added: string[]) => Promise<void> }

/** Shows a term's uses in the draft and steps through them; `null` stops. Says which use is current. */
export type ShowTerm = (id: string | null, step: -1 | 0 | 1) => { at: number; of: number }

export function BriefPanel({ brief, result, readiness, target, footer, pages, edit, addHeading, showTerm, facts }: { brief: Brief; result: Result | null; readiness?: Readiness | null; target: number; footer?: ReactNode; pages?: PagesControl; edit?: TermsControl; addHeading?: AddHeading; showTerm?: ShowTerm; facts?: FactsControl }) {
  const [open, setView] = useState<string | null>(null)
  const google = useGoogleNote(brief)
  // Keyboard focus follows the panel: opening a view moves it to Back, and going back returns it to
  // what opened the view, found again by its `data-opens` key because the list is drawn anew.
  const panel = useRef<HTMLDivElement>(null)
  const backButton = useRef<HTMLButtonElement>(null)
  const opener = useRef<string | null>(null)
  // Safari does not focus a button on click, so the click itself says what opened a view.
  const pressed = useRef<HTMLElement | null>(null)
  const setOpen = (view: string | null) => {
    if (view !== null) {
      const from = pressed.current ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null)
      opener.current = from && panel.current?.contains(from) ? (from.closest<HTMLElement>('[data-opens]')?.dataset.opens ?? null) : null
      pressed.current = null
    }
    setView(view)
  }
  // The panel row that has focus. It can go from under it: a Do next row once the draft is scored
  // again, or a term whose removal is answered after its view has closed.
  const onRow = useRef<HTMLElement | null>(null)
  const listSwitch = () => panel.current?.querySelector<HTMLElement>('.brief-filter [aria-pressed="true"]')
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
  useEffect(() => {
    if (open !== null) {
      if (opener.current !== null) backButton.current?.focus()
      return
    }
    const key = opener.current
    opener.current = null
    const active = document.activeElement
    if (key === null || (active && active !== document.body && !panel.current?.contains(active))) return
    // The opener can be gone (a term just left out), so fall back to the list's switch.
    const row = panel.current?.querySelector<HTMLElement>(`[data-opens="${CSS.escape(key)}"]`)
    ;(row ?? listSwitch())?.focus()
  }, [open])
  const [place, setPlace] = useState({ at: 0, of: 0 })
  // Opening a term shows where it is used in the draft; leaving it clears the marks.
  const openTerm = open?.startsWith(TERM) && brief.terms.some((t) => TERM + t.id === open) ? open.slice(TERM.length) : null
  useEffect(() => {
    if (!showTerm || !openTerm) return
    setPlace(showTerm(openTerm, 0))
    return () => { showTerm(null, 0) }
  }, [showTerm, openTerm])
  // One switch for the list: the target keywords, every coverage term, or the terms still to do.
  const [filter, setFilter] = useState<'keywords' | 'all' | 'todo'>('all')
  const list = useRef<HTMLDivElement>(null)
  // The three views share one scroller, so each starts at its top.
  useEffect(() => { if (list.current) list.current.scrollTop = 0 }, [filter])
  const keywords = useMemo(() => targetKeywords(brief), [brief])
  const shown = useTicker(result?.score ?? 0)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const [adding, setAdding] = useState('')
  const off = (brief.off ?? []).map((t) => t.term)
  const outline = useMemo(() => outlineOf(brief), [brief])
  const factList = useMemo(() => factsOf(brief).facts, [brief])

  const outlineQuestions = outline.searched.length + outline.asked.length
  const outlineHeadings = outline.pages.reduce((n, p) => n + p.headings.length, 0)

  const change = async (nextOff: string[], nextAdded: string[]) => {
    if (!edit || busy) return
    setBusy(true)
    setFailed('')
    try {
      await edit.set(nextOff, nextAdded)
      setOpen(null)
      setAdding('')
    } catch (err) {
      setFailed(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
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
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(null) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  if (!result) return <div className="card grid min-h-0 flex-1 place-items-center text-muted-foreground">Scoring…</div>

  const term = terms.find((t) => TERM + t.id === open)
  // The target keywords have their own tab, so the terms list is the coverage terms alone.
  const keywordIds = keywordTermIds(keywords)
  const coverage = terms.filter((t) => !keywordIds.has(t.id))
  const met = result.score >= target

  return (
    <div
      ref={panel}
      className="card brief-panel flex min-h-0 flex-1 flex-col overflow-hidden"
      data-view-open={open ? '' : undefined}
      // Escape inside an open view goes back one step; the drawer around the panel closes only on the next.
      // An explanation opened by hovering is closed first, wherever the focus is.
      onKeyDown={(e) => { if (e.key === 'Escape' && open) { e.preventDefault(); if (!document.querySelector('[data-explains]')) setOpen(null) } }}
      onClickCapture={(e) => { pressed.current = e.target instanceof HTMLElement ? e.target : null }}
      onClick={() => { pressed.current = null }}
    >
      {open ? (
        <>
          <div className="flex h-12 flex-none items-center gap-2 border-b px-3">
            <button ref={backButton} onClick={() => setOpen(null)} aria-label="Back" className="grid size-8 place-items-center rounded-lg border hover:bg-accent"><ArrowLeft className="size-4" /></button>
            <span className="font-semibold">{term ? 'Why this term' : open === 'pages' ? 'Pages' : open === 'outline' ? 'Outline' : open === 'readiness' ? 'AI search advice' : open === 'readability' ? 'Readability' : open === 'facts' ? 'What AI answers say' : 'How the score adds up'}</span>
            <kbd className="ml-auto">Esc</kbd>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-5">
            {term && showTerm && (
              <div className="mb-4 flex h-9 items-center gap-1 rounded-[10px] bg-muted pr-1 pl-3.5">
                <span role="status">{term.count === 0 ? 'Not in your draft yet' : `Use ${Math.min(Math.max(place.at, 1), term.count)} of ${term.count} in your draft`}</span>
                <button className="tool ml-auto" aria-label="Previous use" title="Previous use" disabled={term.count < 2} onClick={() => setPlace(showTerm(term.id, -1))}><ChevronUp className="size-4" /></button>
                <button className="tool" aria-label="Next use" title="Next use" disabled={term.count < 2} onClick={() => setPlace(showTerm(term.id, 1))}><ChevronDown className="size-4" /></button>
              </div>
            )}
            {term && edit && (
              <div className="mb-4 flex flex-wrap items-center gap-2">
                <button className="btn" disabled={busy} onClick={() => void change([...off, term.term], edit.added)}>Leave this term out</button>
                {addedIn(term, edit.added).length > 0 && <button className="btn" disabled={busy} title="Rebuilds the brief without it" onClick={() => void change(off, withoutAdded(term, edit.added))}>Remove added term</button>}
                {failed && <span className="text-[12.5px] text-over" role="alert">{failed}</span>}
              </div>
            )}
            {term ? <TermEvidence brief={brief} term={term} />
              : open === 'pages' && pages ? <PagesPanel brief={brief} error={pages.error} rebuild={pages.rebuild} />
              : open === 'outline' ? <OutlinePanel brief={brief} add={addHeading} />
              : open === 'readiness' && readiness ? <ReadinessEvidence readiness={readiness} />
              : open === 'readability' && result.reading ? <ReadabilityEvidence brief={brief} reading={result.reading} />
              : open === 'facts' && facts ? <FactsEvidence brief={brief} control={facts} />
                : <ScoreEvidence brief={brief} result={result} target={target} />}
          </div>
        </>
      ) : (
        <div className="brief-body flex min-h-0 flex-1 flex-col overflow-hidden">
          <button data-opens="score" onClick={() => setOpen('score')} className="m-2 flex-none rounded-[10px] bg-muted p-4 text-left hover:bg-accent">
            <div className="flex items-end gap-3">
              <span className="text-[44px] font-bold leading-[0.85] tracking-[-0.04em] tabular-nums" style={{ fontFamily: 'var(--num-font)' }} aria-label={`Score ${result.score} of 100`}>{shown}</span>
              <span className="pb-0.5 leading-tight text-muted-foreground">of 100<br />{met ? 'Target reached' : `${target - result.score} to reach ${target}`}</span>
              <span className="mb-0.5 ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Explain</span>
            </div>
            <div className="relative mt-4 h-2.5 rounded-full bg-track">
              <div className="h-full rounded-full transition-[width] duration-300" style={{ width: `${result.score}%`, background: met ? 'var(--good)' : 'var(--foreground)' }} />
              <div className="absolute -top-1 h-[18px] w-[3px] rounded-full bg-(--brand)" style={{ left: `calc(${target}% - 1.5px)` }} />
            </div>
            <div className="mt-3.5 grid grid-cols-3 gap-2 text-[12.5px]">
              {([['Coverage', result.coverage], ['Usage', result.usage], ['Structure', result.structure]] as const).map(([k, v]) => (
                <div key={k}><span className="text-muted-foreground">{k}</span> <span className="font-semibold tabular-nums">{pct(v)}</span></div>
              ))}
            </div>
          </button>

          {readiness && (
            <button data-opens="readiness" onClick={() => setOpen('readiness')} className="mx-2 mb-1 flex flex-none items-center gap-2.5 rounded-[10px] px-4 py-1.5 text-left hover:bg-muted" aria-label={`AI search advice: ${adviceSummary(readiness)}. Advice only, separate from the content score. Explain`}>
              <span className="ev-dot" data-pass={readiness.checks.every((c) => c.pass)} />
              <span className="flex min-w-0 flex-col leading-tight">
                <span className="truncate font-medium">AI search advice</span>
                <span className="truncate text-[12.5px] text-muted-foreground">{adviceSummary(readiness)}</span>
              </span>
              <span className="ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Explain</span>
            </button>
          )}

          {result.reading && (() => {
            const inside = withinRange(result.reading, brief)
            const summary = readabilitySummary(result.reading, brief)
            return (
              <button data-opens="readability" onClick={() => setOpen('readability')} className="mx-2 mb-1 flex flex-none items-center gap-2.5 rounded-[10px] px-4 py-1.5 text-left hover:bg-muted" aria-label={`Readability: ${summary}. A guide only, never scored. Explain`}>
                {inside === null ? <span className="w-[7px] flex-none" /> : <span className="ev-dot" data-pass={inside} />}
                <span className="flex min-w-0 flex-col leading-tight">
                  <span className="truncate font-medium">Readability</span>
                  <span className="truncate text-[12.5px] text-muted-foreground">{summary}</span>
                </span>
                <span className="ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Explain</span>
              </button>
            )
          })()}

          {facts && (() => {
            const summary = tickedSummary(factList, facts.ticked)
            return (
              <button data-opens="facts" onClick={() => setOpen('facts')} className="mx-2 mb-1 flex flex-none items-center gap-2.5 rounded-[10px] px-4 py-1.5 text-left hover:bg-muted" aria-label={`What AI answers say: ${summary}. Your own checklist, never scored. Open`}>
                <span className="w-[7px] flex-none" />
                <span className="flex min-w-0 flex-col leading-tight">
                  <span className="truncate font-medium">What AI answers say</span>
                  <span className="truncate text-[12.5px] text-muted-foreground">{summary}</span>
                </span>
                <span className="ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Open</span>
              </button>
            )
          })()}


          {pages && (
            <button data-opens="pages" onClick={() => setOpen('pages')} className="mx-2 flex h-9 flex-none items-center gap-2 rounded-[10px] px-4 text-left hover:bg-muted">
              <span className="font-medium">Pages</span>
              <span className={pages.error ? 'text-over' : 'text-muted-foreground'}>{pages.error ? 'Last rebuild did not work' : `${brief.competitors.filter((c) => !c.excluded).length} of ${brief.competitors.length} read`}</span>
              <span className="ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Change</span>
            </button>
          )}

          <button data-opens="outline" onClick={() => setOpen('outline')} className="mx-2 flex h-9 flex-none items-center gap-2 rounded-[10px] px-4 text-left hover:bg-muted">
            <span className="font-medium">Outline</span>
            <span className="min-w-0 truncate text-muted-foreground">
              {outlineQuestions} {outlineQuestions === 1 ? 'question' : 'questions'} · {outline.kept ? `${outlineHeadings} ${outlineHeadings === 1 ? 'heading' : 'headings'}` : 'rebuild for headings'}
            </span>
            <span className="ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">View</span>
          </button>

          {result.actions.length > 0 && (
            <div className="flex-none px-4 pb-3 pt-2">
              <h2 className="text-[12.5px] font-medium text-muted-foreground">Do next</h2>
              <ul className="mt-1.5">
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

          <div className="brief-filter flex flex-none flex-wrap items-center gap-2 border-t px-4 py-2.5">
            <div className="seg">
              <button aria-pressed={filter === 'keywords'} aria-label="Target keywords" onClick={() => setFilter('keywords')}>Keywords</button>
              <button aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>Terms</button>
              <button aria-pressed={filter === 'todo'} onClick={() => setFilter('todo')}>To do</button>
            </div>
            <span className="ml-auto text-[12.5px] tabular-nums text-muted-foreground">{filter === 'keywords' ? `${keywords.length} ${keywords.length === 1 ? 'keyword' : 'keywords'}` : `${covered(coverage)} of ${coverage.length} covered`}</span>
          </div>
          <div ref={list} className="brief-terms min-h-0 flex-1 overflow-y-auto px-4 pb-6">
            {filter === 'keywords' ? <>
              {failed && !open && <p className="mt-3 text-[12.5px] text-over" role="alert">{failed}</p>}
              <KeywordsList brief={brief} result={result} keywords={keywords} canEdit={Boolean(edit)} open={(id) => setOpen(TERM + id)} />
            </> : <>
            <TooltipProvider delay={300}>
            {tiers.map((tier) => {
              const all = coverage.filter((t) => t.tier === tier)
              const list = filter === 'todo' ? all.filter((t) => t.status !== 'ok') : all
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
            </TooltipProvider>
            {edit && (
              <>
                {brief.off && brief.off.length > 0 && (
                  <section className="mt-4">
                    <h3 className="flex items-baseline justify-between text-[12.5px] font-medium">Left out<span className="font-normal text-muted-foreground">not scored</span></h3>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {brief.off.map((t) => (
                        <button key={t.id} className="tag" disabled={busy} title="Use this term again" aria-label={`${t.term}. Left out. Use this term again.`} onClick={() => void change(off.filter((o) => o !== t.term), edit.added)}>{t.term}<b>+</b></button>
                      ))}
                    </div>
                  </section>
                )}
                <form className="mt-5" onSubmit={(e) => { e.preventDefault(); if (adding.trim()) void change(off, [...edit.added, adding]) }}>
                  <div className="box flex items-center gap-2 px-3 py-1.5">
                    <input aria-label="Add a term" aria-describedby="add-term-hint" value={adding} maxLength={120} onChange={(e) => setAdding(e.target.value)} placeholder="Add a term" className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground" />
                    <button className="btn h-7! px-2.5! text-[12.5px]" disabled={busy || !adding.trim()}>Add</button>
                  </div>
                  <p id="add-term-hint" className="mt-1.5 text-[12.5px] text-muted-foreground">{failed && !open ? <span className="text-over" role="alert">{failed}</span> : 'Adding a term rebuilds the brief from the same pages. No new search.'}{google && ` ${google.text}`}</p>
                </form>
              </>
            )}
            </>}
            {footer}
          </div>
        </div>
      )}
    </div>
  )
}
