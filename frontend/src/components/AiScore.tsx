// The AI search score in the brief panel (decision 0074): what AI answers say and the draft does not,
// whether it answers up front, and how easy it is to read and quote. The scorer gives every number and
// every line of advice; this shows them, and carries the writer's own ticks.
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { aiAverage, type AiChoice, type AiPointResult, type AiScore, type AiWeights, type Brief, type Readiness } from '@openoptimize/scorer'
import { ChevronDown } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { saidBy } from '@/lib/answers'
import { factTexts, isIgnored, runCheck, type Checked, type Choices } from '@/lib/ai-score'
import { factsOf, missingNote } from '@/lib/facts'
import { pct, pts, shortDate } from '@/lib/format'
import type { AiCheck, AiPage } from '@/lib/types'
import { HowFound, PointAnswers } from './FactSources'
import { Notice } from './Head'

/** Saves the writer's say on the facts of one point, or takes it back, and gives back every choice the draft now has. */
export type ChooseFacts = (facts: string[], choice: AiChoice | null) => Promise<{ facts_ticked: string[]; facts_missing: string[] }>

/** Sets the facts of one point aside, or brings them back, and gives back every fact set aside. */
export type IgnoreFacts = (facts: string[], ignored: boolean) => Promise<{ facts_ignored: string[] }>

/**
 * What a person said about the facts, saved apart from the draft's text. A change shows at once and is
 * sent in the order it was made, one after another, so a quick change of mind cannot land the wrong way
 * round. Only the answer to the latest is shown; one that fails puts back what the server last said.
 */
function useSaid<S, C>(initial: S, send: ((facts: string[], change: C) => Promise<S>) | undefined, apply: (now: S, facts: string[], change: C) => S, unsaved: string) {
  const [said, setSaid] = useState(initial)
  const [error, setError] = useState('')
  const queue = useRef<Promise<void>>(Promise.resolve())
  const latest = useRef(0)
  const confirmed = useRef(initial)
  const waiting = useRef(0)
  const dropped = useRef(false)
  // One that was not saved is still unsaved work: leaving asks first, until the person changes another or agrees to lose it.
  const failed = useRef(false)
  const say = useCallback((facts: string[], change: C) => {
    if (!send) return
    setError('')
    failed.current = false
    setSaid((now) => apply(now, facts, change))
    const n = ++latest.current
    waiting.current++
    queue.current = queue.current.then(async () => {
      if (dropped.current) return
      try {
        confirmed.current = await send(facts, change)
        if (n === latest.current) setSaid(confirmed.current)
      } catch (err) {
        if (n === latest.current) setSaid(confirmed.current)
        failed.current = true
        setError(err instanceof ApiError ? err.message : unsaved)
      } finally {
        waiting.current--
      }
    })
  }, [send, apply, unsaved])
  // Changes still being sent hold up leaving, as an unsaved draft does: sent later, they could land on
  // top of a newer one made once the brief is open again.
  const [saver] = useState(() => ({
    settle: async () => { await queue.current },
    pending: () => !dropped.current && (waiting.current > 0 || failed.current),
    discard: () => { dropped.current = true },
  }))
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (saver.pending()) e.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [saver])
  return { said, say: send ? say : undefined, error, saver }
}

const withChoice = (now: Choices, facts: string[], choice: AiChoice | null): Choices => {
  const rest = Object.fromEntries(Object.entries(now).filter(([f]) => !facts.includes(f)))
  return choice ? { ...rest, ...Object.fromEntries(facts.map((f) => [f, choice])) } : rest
}

/** The writer's ticks and unticks. */
export function useFactChoices(initial: Choices, send: ChooseFacts | undefined, read: (ticked: string[], missing: string[]) => Choices) {
  const save = useMemo(() => send && (async (facts: string[], choice: AiChoice | null) => {
    const saved = await send(facts, choice)
    return read(saved.facts_ticked, saved.facts_missing)
  }), [send, read])
  const { said, say, error, saver } = useSaid(initial, save, withChoice, 'That tick was not saved. Try again.')
  return { choices: said, choose: say, error, saver }
}

const withIgnored = (now: string[], facts: string[], ignored: boolean) => {
  const rest = now.filter((f) => !facts.includes(f))
  return ignored ? [...rest, ...facts] : rest
}

/** The facts set aside as not for this draft. They never reach the scorer (decision 0090). */
export function useIgnoredFacts(initial: string[], send: IgnoreFacts | undefined) {
  const save = useMemo(() => send && (async (facts: string[], ignored: boolean) => (await send(facts, ignored)).facts_ignored), [send])
  const { said, say, error, saver } = useSaid(initial, save, withIgnored, 'That was not saved. Try again.')
  return { ignored: said, ignore: say, error, saver }
}

/** The draft's last check, and how to run another. `settle` saves the draft first and gives its revision, or null when it could not. */
export function useAiCheck(brief: Brief, given: { check: AiCheck | null; pages: AiPage[] | null; weights: AiWeights }, briefId: string | undefined, settle: () => Promise<number | null>) {
  const { check, pages, weights } = given
  const [saved, setSaved] = useState({ check, pages, weights })
  const [progress, setProgress] = useState<string | null>(null)
  const [error, setError] = useState('')
  const running = useRef<AbortController | null>(null)
  const facts = useRef<string[]>([])
  facts.current = factTexts(brief)
  // A rebuild brings the brief back with what still holds of either. An answer to something asked
  // before the last check finished knows nothing of it, so it does not replace it.
  useEffect(() => {
    setSaved((now) => (now.check && (!check || Date.parse(check.at) < Date.parse(now.check.at)) ? now : { check, pages, weights }))
  }, [check, pages, weights])
  // Leaving stops the waiting, not the check: its result is there when the draft is next opened.
  useEffect(() => () => running.current?.abort(), [])
  const run = async () => {
    if (!briefId || running.current) return
    const control = new AbortController()
    running.current = control
    setError('')
    setProgress('Saving the draft…')
    const show = (found: Checked) => {
      // Labels for another list of facts would give this one a wrong score.
      if (found.facts.join('\n') !== facts.current.join('\n')) throw new Error('This brief was rebuilt somewhere else. Reload the page to see it with its new facts.')
      setSaved({ check: found.check, pages: found.pages, weights: found.weights })
    }
    try {
      const revision = await settle()
      if (revision === null) throw new Error('The draft is not saved yet, so it was not checked. Try again once it is.')
      // The screen may have closed while the draft was saving. A check costs money, so none starts then.
      if (control.signal.aborted) return
      const done = await runCheck(briefId, revision, setProgress, show, control.signal)
      if (done && !control.signal.aborted) show(done)
    } catch (err) {
      if (!control.signal.aborted) setError(err instanceof Error ? err.message : 'We couldn’t check the draft. Try again in a minute.')
    } finally {
      running.current = null
      if (!control.signal.aborted) setProgress(null)
    }
  }
  return { ...saved, progress, error, run: briefId ? () => void run() : undefined }
}

export type AiControl = {
  score: AiScore | null
  check: AiCheck | null
  /** The ranking pages' parts, once checked. */
  pages: AiPage[] | null
  weights: AiWeights
  /** The ticks are from an earlier version of the draft or the brief. */
  stale: boolean
  /** What a running check is doing, or null. */
  progress: string | null
  error: string
  /** Absent where this person cannot start a check. */
  run?: () => void
  /** Absent where the ticks can only be seen. */
  choose?: (facts: string[], choice: AiChoice | null) => void
  choiceError: string
  /** The facts set aside as not for this draft. They still count as not covered. */
  ignored: string[]
  /** Absent where a fact cannot be set aside or brought back. */
  ignore?: (facts: string[], ignored: boolean) => void
  /** The writer's choices as they stand now. The score follows a moment later. */
  choices: Choices
  /** Set where this person can rebuild the brief, so the empty state can say how. */
  canRebuild: boolean
}

const PARTS = [
  { key: 'coverage', name: 'Facts covered', note: 'How much of what AI answers say the draft covers. Facts that answer the question count three times.' },
  { key: 'opening', name: 'Answer up front', note: 'Whether the first 100 words answer the question.' },
  { key: 'quotable', name: 'Clear and quotable', note: 'Whether the draft is easier to read and quote.' },
] as const

/**
 * What a tick or an untick means for a point: the writer's word only where it differs from the check's.
 * Ticking back what the writer had unticked returns it to the check, so the next one can change it.
 */
export function choiceFor(p: AiPointResult, on: boolean, check: AiCheck | null, choices: Choices = {}, pasted = false): AiChoice | null {
  const found = p.facts.some((f) => check?.ticks[f]?.label === 'covered')
  if (!on) return found ? 'missing' : null
  // With pasted facts in the draft the check's own label may no longer count, so the tick is the writer's.
  return found && !pasted && p.facts.some((f) => choices[f] === 'missing') ? null : 'covered'
}

/** Whether a point shows as ticked: what was just pressed, before the score has caught up. */
function ticked(p: AiPointResult, choices: Choices): boolean {
  if (p.facts.some((f) => choices[f] === 'covered')) return true
  if (p.facts.some((f) => choices[f] === 'missing')) return false
  return p.state === 'covered'
}

const STATE: Record<AiPointResult['state'], string> = { covered: 'Covered', contradicted: 'Check this', copied: 'Pasted, so it does not count', missing: 'Not covered' }

type Pressed = { lead: string; on: 'point' | 'ignore' }

function Point({ brief, p, control, onPress, aside }: { brief: Brief; p: AiPointResult; control: AiControl; onPress: (pressed: Pressed) => void; aside?: 'ignore' | 'back' }) {
  const { choose, check, choices, ignore } = control
  const [open, setOpen] = useState(false)
  const id = useId()
  const from = useMemo(() => saidBy(brief, p.facts), [brief, p.facts])
  const count = `${p.answers} ${p.answers === 1 ? 'answer' : 'answers'}`
  const said = p.by === null ? 'Not checked' : `${STATE[p.state]}${p.by === 'writer' ? ' (your tick)' : ''}`
  return (
    <li>
      <label className="flex items-start gap-2.5">
        <input
          type="checkbox"
          className="mt-0.5 size-4 flex-none accent-(--brand)"
          data-point={p.lead}
          aria-describedby={`${id}-state`}
          checked={ticked(p, choices)}
          disabled={!choose}
          onChange={(e) => { onPress({ lead: p.lead, on: 'point' }); choose?.(p.facts, choiceFor(p, e.target.checked, check, choices, control.score?.pasted)) }}
        />
        <span className="min-w-0 flex-1 text-[13px]">{p.lead}</span>
        {control.score?.score !== null && p.gain > 0 && <span className="ev-calc flex-none">{pts(p.gain)}</span>}
      </label>
      <div className="mt-1 flex items-start gap-3 pl-6.5">
        <span className="ev-part-note mt-0! min-w-0 flex-1">
          <span id={`${id}-state`}>{said}</span> · {from.length > 0 ? (
            <button
              className="font-medium whitespace-nowrap underline-offset-2 hover:text-foreground hover:underline"
              aria-expanded={open}
              aria-controls={open ? `${id}-answers` : undefined}
              aria-label={`${count} behind: ${p.lead}`}
              onClick={() => setOpen(!open)}
            >{count}<ChevronDown className={`ml-0.5 inline size-3 align-[-1px] ${open ? 'rotate-180' : ''}`} aria-hidden /></button>
          ) : count}{p.direct ? ' · answers the question' : ''}
        </span>
        {aside && ignore && (
          <button
            className="flex-none text-[12.5px] font-medium text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            data-ignore={p.lead}
            aria-label={`${aside === 'ignore' ? 'Skip' : 'Bring back'}: ${p.lead}`}
            onClick={() => { onPress({ lead: p.lead, on: 'ignore' }); ignore(p.facts, aside === 'ignore') }}
          >{aside === 'ignore' ? 'Skip' : 'Bring back'}</button>
        )}
      </div>
      {open && from.length > 0 && <PointAnswers id={`${id}-answers`} lead={p.lead} facts={from} />}
    </li>
  )
}

const NOTHING = (control: AiControl) => (control.canRebuild ? 'Choose Rebuild brief in the More menu to get them.' : 'Ask the person who shared this brief to rebuild it.')

function noScore(ai: AiScore, brief: Brief, control: AiControl): string {
  const { collected, answered } = factsOf(brief)
  if (ai.why === 'language') return 'The score reads English only for now. You can still tick what your draft covers.'
  if (ai.why === 'few_facts') return 'AI answers agreed on too little for a fair score. You can still tick what your draft covers.'
  if (ai.why === 'no_facts') {
    if (!collected) return `This brief was built before AI answers were collected, so it has no facts. ${NOTHING(control)}`
    return answered ? 'No two AI answers said the same thing for this keyword, so there is nothing to score.' : 'No AI answers came back for this keyword, so there is nothing to score.'
  }
  if (control.run) return 'Check the draft to see how much of what AI answers say it covers.'
  return control.canRebuild ? 'This draft has not been checked. Checks need a DataForSEO login on this install.' : 'This draft has not been checked. Someone who can change this brief can check it.'
}

export function AiScoreEvidence({ brief, control, tips }: { brief: Brief; control: AiControl; tips: Readiness | null }) {
  const ai = control.score
  // A tick, or setting a fact aside, moves it to another list, which would leave the keyboard at the top of the page.
  const box = useRef<HTMLDivElement>(null)
  const pressed = useRef<Pressed | null>(null)
  const onPress = (now: Pressed) => { pressed.current = now }
  useLayoutEffect(() => {
    if (pressed.current === null || document.activeElement !== document.body) return
    const { lead, on } = pressed.current
    ;[...(box.current?.querySelectorAll<HTMLElement>(`[data-${on}]`) ?? [])].find((el) => el.dataset[on] === lead)?.focus({ preventScroll: true })
    pressed.current = null
  }, [ai, control.ignored])
  if (!ai) return <p className="ev-sub">Scoring…</p>
  const average = control.pages ? aiAverage(control.pages, control.weights) : null
  const scored = ai.score !== null
  const checkable = ai.why === null || ai.why === 'unchecked'
  const byGain = [...ai.points].sort((a, b) => b.gain - a.gain || b.answers - a.answers)
  const uncovered = byGain.filter((p) => p.state !== 'covered')
  const open = uncovered.filter((p) => !isIgnored(p, control.ignored))
  const ignored = uncovered.filter((p) => isIgnored(p, control.ignored))
  const covered = byGain.filter((p) => p.state === 'covered')
  const note = missingNote(factsOf(brief).missing)
  const open_tips = tips?.checks.filter((c) => !c.pass) ?? []

  return (
    <div className="ev" ref={box}>
      <div className="ev-title">{scored ? `AI search score ${ai.score} of 100` : 'AI search score'}</div>
      <div className="ev-sub">
        {scored
          ? average ? `Ranking pages average ${average.score}, from ${average.pages} of them.` : 'It does not change the content score.'
          : noScore(ai, brief, control)}
      </div>

      {checkable && (control.run || control.progress !== null || control.stale) && (
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
          {control.run && <button className="btn" disabled={control.progress !== null} onClick={control.run}>{control.check ? 'Check again' : 'Check the draft'}</button>}
          <span className="min-w-0 flex-1 text-[12.5px] text-muted-foreground" role="status">
            {[
              control.progress ?? (control.stale || !control.check ? '' : `Checked ${shortDate(control.check.at)}.`),
              control.stale && 'The ticks are from an earlier version of this draft.',
              // Also after a rebuild, which can leave the ranking pages to be checked again.
              control.run && control.progress === null && (control.pages ? !control.check && 'A check costs about 1 US cent.' : 'The next check also reads the ranking pages, so it costs about 4 US cents. Later ones cost about 1.'),
            ].filter(Boolean).join(' ')}
          </span>
        </div>
      )}
      {control.error && <div className="mt-3"><Notice tone="over">{control.error}</Notice></div>}

      {ai.warnings.length > 0 && (
        <div className="mt-4">
          <Notice tone="low">
            <span className="font-medium">{ai.warnings.length === 1 ? 'A line in your draft disagrees' : `${ai.warnings.length} lines in your draft disagree`} with AI answers</span>
            <div>Find out which is right. If yours is, leave it.</div>
            <ul className="mt-2 grid gap-2">
              {ai.warnings.map((w) => <li key={w.fact}><span className="font-medium">You say</span> “{w.quote}”<br /><span className="font-medium">AI answers say</span> “{w.fact}”</li>)}
            </ul>
          </Notice>
        </div>
      )}

      {checkable && (
        <div className="ev-parts">
          {PARTS.map((part) => {
            const share = ai[part.key]
            const of = ai.weights[part.key]
            return (
              <div key={part.key}>
                <div className="ev-part-top"><span>{part.name}</span><span className="ev-calc">{share === null ? `– of ${of}` : `${Number((share * of).toFixed(1))} of ${of}`}</span></div>
                <span className="ev-bar"><i style={{ width: pct(share ?? 0) }} /></span>
                <div className="ev-part-note">{part.note}</div>
              </div>
            )
          })}
        </div>
      )}

      {ai.pasted && <div className="mt-4"><Notice tone="low">Some facts are pasted word for word, so they do not count. Say them in your own words.</Notice></div>}
      {control.choiceError && <div className="mt-4"><Notice tone="over">{control.choiceError}</Notice></div>}

      {ai.points.length > 0 && (
        <>
          <h3 className="mt-5 font-medium">What AI answers say</h3>
          <p className="ev-part-note">
            {control.choose ? 'Tick or untick a fact if the check got it wrong. Your tick is kept. Skip one that is not for this draft.' : 'You can see the ticks but not change them here.'}
          </p>
          <HowFound brief={brief} />
          {open.length > 0 && <ul className="ev-parts" aria-label="Facts to cover">{open.map((p) => <Point key={p.lead} brief={brief} p={p} control={control} onPress={onPress} aside="ignore" />)}</ul>}
          {covered.length > 0 && (
            <>
              <h4 className="mt-4 text-[12.5px] font-medium text-muted-foreground">Covered</h4>
              <ul className="ev-parts mt-2!" aria-label="Facts covered">{covered.map((p) => <Point key={p.lead} brief={brief} p={p} control={control} onPress={onPress} />)}</ul>
            </>
          )}
          {ignored.length > 0 && (
            <>
              <h4 className="mt-4 text-[12.5px] font-medium text-muted-foreground">Skipped</h4>
              <p className="ev-part-note">Set aside for this draft. They still count in the score as not covered.</p>
              <ul className="ev-parts mt-2!" aria-label="Facts skipped">{ignored.map((p) => <Point key={p.lead} brief={brief} p={p} control={control} onPress={onPress} aside="back" />)}</ul>
            </>
          )}
        </>
      )}
      {ai.points.length === 0 && <HowFound brief={brief} />}
      {note && <p className="ev-note">{note}</p>}

      {checkable && (['opening', 'quotable'] as const).map((part) => (
        <div key={part}>
          <h3 className="mt-5 font-medium">{PARTS.find((p) => p.key === part)!.name}</h3>
          <div className="ev-parts mt-2!">
            {ai.checks.filter((c) => c.part === part).map((c) => (
              <div key={c.id} data-pass={!c.fix}>
                <div className="ev-part-top">
                  <span className="flex items-center gap-2"><span className="ev-dot" data-pass={!c.fix} />{c.name}</span>
                  <span className="ev-calc">{c.fix ? pts(c.gain) : 'Done'}</span>
                </div>
                <div className="text-[13px] break-words">{c.found}</div>
                {c.fix && <div className="mt-1 text-[13px] font-medium break-words">{c.fix}</div>}
                <div className="ev-part-note">{c.about}</div>
              </div>
            ))}
          </div>
        </div>
      ))}

      {tips && (
        <>
          <h3 className="mt-5 font-medium">Tips</h3>
          <p className="ev-part-note">{open_tips.length ? 'Good practice, with no points.' : 'Nothing to change.'}</p>
          {open_tips.length > 0 && (
            <div className="ev-parts mt-2!">
              {open_tips.map((c) => (
                <div key={c.id} data-pass={false}>
                  <div className="ev-part-top"><span className="flex items-center gap-2"><span className="ev-dot" data-pass={false} />{c.name}</span></div>
                  <div className="text-[13px]">{c.found}</div>
                  <div className="mt-1 text-[13px] font-medium">{c.fix}</div>
                  <div className="ev-part-note">{c.about}</div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      <p className="ev-note">
        The score says how much of what AI answers say is in your draft, not whether it is right, and it does not promise a ranking or a citation.
        {control.run && ' A check sends lines of your draft to Google’s Gemini through your DataForSEO account, only when you press the button.'}
        {control.check && ' A small model ticks the facts; the points are worked out by fixed rules.'} Scorer {ai.scorer}.
      </p>
    </div>
  )
}
