// The AI search score in the brief panel (decision 0074): what AI answers say and the draft does not,
// whether it answers up front, and how easy it is to read and quote. The scorer gives every number and
// every line of advice; this shows them, and carries the writer's own ticks.
import { useCallback, useEffect, useRef, useState } from 'react'
import { aiAverage, type AiChoice, type AiPointResult, type AiScore, type AiWeights, type Brief, type Readiness } from '@openoptimize/scorer'
import { ApiError } from '@/lib/api'
import { runCheck, type Checked, type Choices } from '@/lib/ai-score'
import { factsOf, missingNote } from '@/lib/facts'
import { pct, pts, shortDate } from '@/lib/format'
import type { AiCheck, AiPage } from '@/lib/types'
import { Notice } from './Head'

/** Saves the writer's say on the facts of one point, or takes it back, and gives back every choice the draft now has. */
export type ChooseFacts = (facts: string[], choice: AiChoice | null) => Promise<{ facts_ticked: string[]; facts_missing: string[] }>

/**
 * The writer's choices. One shows at once and is sent in the order it was made, one after another, so a
 * quick change of mind cannot land the wrong way round. Only the answer to the latest is shown; one that
 * fails puts back what the server last said.
 */
export function useFactChoices(initial: Choices, send: ChooseFacts | undefined, read: (ticked: string[], missing: string[]) => Choices) {
  const [choices, setChoices] = useState(initial)
  const [error, setError] = useState('')
  const queue = useRef<Promise<void>>(Promise.resolve())
  const latest = useRef(0)
  const confirmed = useRef(initial)
  const choose = useCallback((facts: string[], choice: AiChoice | null) => {
    if (!send) return
    setError('')
    setChoices((now) => {
      const rest = Object.fromEntries(Object.entries(now).filter(([f]) => !facts.includes(f)))
      return choice ? { ...rest, ...Object.fromEntries(facts.map((f) => [f, choice])) } : rest
    })
    const n = ++latest.current
    queue.current = queue.current.then(async () => {
      try {
        const saved = await send(facts, choice)
        confirmed.current = read(saved.facts_ticked, saved.facts_missing)
        if (n === latest.current) setChoices(confirmed.current)
      } catch (err) {
        if (n === latest.current) setChoices(confirmed.current)
        setError(err instanceof ApiError ? err.message : 'That tick was not saved. Try again.')
      }
    })
  }, [send, read])
  return { choices, choose: send ? choose : undefined, error }
}

/** The draft's last check, and how to run another. `settle` saves the draft first and gives its revision, or null when it could not. */
export function useAiCheck(initial: AiCheck | null, pages: AiPage[] | null, briefId: string | undefined, settle: () => Promise<number | null>) {
  const [saved, setSaved] = useState<Checked>({ check: initial, pages })
  const [progress, setProgress] = useState<string | null>(null)
  const [error, setError] = useState('')
  const running = useRef<AbortController | null>(null)
  // A rebuild brings the brief back with what still holds of either.
  useEffect(() => setSaved({ check: initial, pages }), [initial, pages])
  // Leaving stops the waiting, not the check: its result is there when the draft is next opened.
  useEffect(() => () => running.current?.abort(), [])
  const run = async () => {
    if (!briefId || running.current) return
    const control = new AbortController()
    running.current = control
    setError('')
    setProgress('Saving the draft…')
    try {
      const revision = await settle()
      if (revision === null) throw new Error('The draft is not saved yet, so it was not checked. Try again once it is.')
      const done = await runCheck(briefId, revision, setProgress, setSaved, control.signal)
      if (!control.signal.aborted) setSaved(done)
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
  /** Set where this person can rebuild the brief, so the empty state can say how. */
  canRebuild: boolean
}

const PARTS = [
  { key: 'coverage', name: 'Coverage', note: 'How much of what AI answers say the draft covers. Facts that answer the question count three times.' },
  { key: 'opening', name: 'Answer up front', note: 'Whether the first 100 words answer the question.' },
  { key: 'quotable', name: 'Clear and quotable', note: 'Whether the draft is easier to read and quote.' },
] as const


/** What a tick or an untick means for a point: the writer's word only where it differs from the check's. */
export function choiceFor(p: AiPointResult, on: boolean, check: AiCheck | null): AiChoice | null {
  if (on) return 'covered'
  return p.facts.some((f) => check?.ticks[f]?.label === 'covered') ? 'missing' : null
}

const STATE: Record<AiPointResult['state'], string> = { covered: 'Covered', contradicted: 'Check this', copied: 'Pasted, so it does not count', missing: 'Not covered' }

function Point({ p, control }: { p: AiPointResult; control: AiControl }) {
  const { choose, check } = control
  const said = p.by === null ? 'Not checked' : `${STATE[p.state]}${p.by === 'writer' ? ' (your tick)' : ''}`
  return (
    <li>
      <label className="flex items-start gap-2.5">
        <input
          type="checkbox"
          className="mt-0.5 size-4 flex-none accent-(--brand)"
          checked={p.state === 'covered'}
          disabled={!choose}
          onChange={(e) => choose?.(p.facts, choiceFor(p, e.target.checked, check))}
        />
        <span className="min-w-0 flex-1">
          <span className="block text-[13px]">{p.lead}</span>
          <span className="ev-part-note block">
            {said} · {p.answers} {p.answers === 1 ? 'answer' : 'answers'}{p.direct ? ' · answers the question' : ''}
          </span>
        </span>
        {control.score?.score !== null && p.gain > 0 && <span className="ev-calc flex-none">{pts(p.gain)}</span>}
      </label>
    </li>
  )
}

const NOTHING = (control: AiControl) => (control.canRebuild ? 'Rebuild the brief to get them: change its pages or add a term.' : 'Ask the person who shared this brief to rebuild it.')

function noScore(ai: AiScore, brief: Brief, control: AiControl): string {
  const { collected, answered } = factsOf(brief)
  if (ai.why === 'language') return 'The score reads English only for now. You can still tick what your draft covers.'
  if (ai.why === 'few_facts') return 'AI answers agreed on too little for a fair score. You can still tick what your draft covers.'
  if (ai.why === 'no_facts') {
    if (!collected) return `This brief was built before AI answers were collected, so it has no facts. ${NOTHING(control)}`
    return answered ? 'No two AI answers said the same thing for this keyword, so there is nothing to score.' : 'No AI answers came back for this keyword, so there is nothing to score.'
  }
  return control.run ? 'Check the draft to see how much of what AI answers say it covers.' : 'This draft has not been checked. Someone who can change this brief can check it.'
}

export function AiScoreEvidence({ brief, control, tips }: { brief: Brief; control: AiControl; tips: Readiness | null }) {
  const ai = control.score
  if (!ai) return <p className="ev-sub">Scoring…</p>
  const average = control.pages ? aiAverage(control.pages, control.weights) : null
  const scored = ai.score !== null
  const checkable = ai.why === null || ai.why === 'unchecked'
  const byGain = [...ai.points].sort((a, b) => b.gain - a.gain || b.answers - a.answers)
  const open = byGain.filter((p) => p.state !== 'covered')
  const covered = byGain.filter((p) => p.state === 'covered')
  const note = missingNote(factsOf(brief).missing)
  const open_tips = tips?.checks.filter((c) => !c.pass) ?? []

  return (
    <div className="ev">
      <div className="ev-title">{scored ? `AI search score ${ai.score} of 100` : 'AI search score'}</div>
      <div className="ev-sub">
        {scored
          ? average ? `Ranking pages average ${average.score}, from ${average.pages} of them.` : 'Separate from the content score, which it never changes.'
          : noScore(ai, brief, control)}
      </div>

      {checkable && (control.run || control.progress !== null || control.stale) && (
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
          {control.run && <button className="btn" disabled={control.progress !== null} onClick={control.run}>{control.check ? 'Check again' : 'Check the draft'}</button>}
          <span className="min-w-0 flex-1 text-[12.5px] text-muted-foreground" role="status">
            {control.progress ?? (control.stale ? 'The ticks are from an earlier version of this draft.' : control.check ? `Checked ${shortDate(control.check.at)}.` : 'The first check costs about 4 US cents, later ones about 1.')}
          </span>
        </div>
      )}
      {control.error && <div className="mt-3"><Notice tone="over">{control.error}</Notice></div>}

      {ai.warnings.length > 0 && (
        <div className="mt-4">
          <Notice tone="low">
            <span className="font-medium">Check {ai.warnings.length === 1 ? 'this line' : 'these lines'}. AI answers say something else, and either could be wrong.</span>
            <ul className="mt-2 grid gap-2">
              {ai.warnings.map((w) => <li key={w.fact}>Your draft: “{w.quote}”<br />AI answers: “{w.fact}”</li>)}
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
            {control.choose ? 'Tick or untick a fact if the check got it wrong. Your tick is kept.' : 'You can see the ticks but not change them here.'}
          </p>
          {open.length > 0 && <ul className="ev-parts" aria-label="Facts to cover">{open.map((p) => <Point key={p.lead} p={p} control={control} />)}</ul>}
          {covered.length > 0 && (
            <>
              <h4 className="mt-4 text-[12.5px] font-medium text-muted-foreground">Covered</h4>
              <ul className="ev-parts mt-2!" aria-label="Facts covered">{covered.map((p) => <Point key={p.lead} p={p} control={control} />)}</ul>
            </>
          )}
        </>
      )}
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
