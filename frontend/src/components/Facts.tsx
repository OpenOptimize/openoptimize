// What AI answers say about the keyword, as a checklist the writer ticks. The writer decides
// what the draft covers: nothing here reads the draft, and a tick never changes the score.
import { useCallback, useRef, useState } from 'react'
import type { Brief } from '@openoptimize/scorer'
import { ApiError } from '@/lib/api'
import { engineName, factsOf, missingNote, tickedSummary } from '@/lib/facts'
import { Notice } from './Head'

/** Sends one tick and gives back every tick the draft now has. */
export type TickFact = (fact: string, on: boolean) => Promise<{ facts_ticked: string[] }>

/**
 * The writer's ticks. A tick shows at once and is sent in the order it was made, one after
 * another, so a quick tick and untick of the same fact cannot land the wrong way round. Only
 * the answer to the latest tick is shown; one that fails puts back what the server last said.
 */
export function useFactTicks(initial: string[], send?: TickFact): { ticked: string[]; tick?: (fact: string, on: boolean) => void; error: string } {
  const [ticked, setTicked] = useState(initial)
  const [error, setError] = useState('')
  const queue = useRef<Promise<void>>(Promise.resolve())
  const latest = useRef(0)
  const confirmed = useRef(initial)
  const tick = useCallback((fact: string, on: boolean) => {
    if (!send) return
    setError('')
    setTicked((now) => (on ? (now.includes(fact) ? now : [...now, fact]) : now.filter((t) => t !== fact)))
    const n = ++latest.current
    queue.current = queue.current.then(async () => {
      try {
        const saved = await send(fact, on)
        confirmed.current = saved.facts_ticked
        if (n === latest.current) setTicked(saved.facts_ticked)
      } catch (err) {
        if (n === latest.current) setTicked(confirmed.current)
        setError(err instanceof ApiError ? err.message : 'That tick was not saved. Try again.')
      }
    })
  }, [send])
  return { ticked, tick: send ? tick : undefined, error }
}

/** The writer's ticks, and how to change one. `tick` is absent where the ticks can only be seen. */
export type FactsControl = {
  ticked: string[]
  tick?: (fact: string, on: boolean) => void
  error: string
  /** Set where this person can rebuild the brief, so the empty state can say how. */
  canRebuild: boolean
}

export function FactsEvidence({ brief, control }: { brief: Brief; control: FactsControl }) {
  const { collected, answered, facts, missing } = factsOf(brief)
  const note = missingNote(missing)
  const on = new Set(control.ticked)
  const { tick } = control

  if (facts.length === 0) {
    const how = control.canRebuild ? 'Rebuild the brief to get them: change its pages or add a term.' : 'Ask the person who shared this brief to rebuild it.'
    return (
      <div className="ev">
        <div className="ev-title">What AI answers say</div>
        <p className="ev-sub">
          {collected && !answered
            ? 'No AI answers came back for this keyword, so there are no facts to list.'
            : collected
            ? 'No two AI answers said the same thing for this keyword, so there are no facts to list.'
            : `This brief was built before AI answers were collected, so it has no facts. ${how}`}
        </p>
        {note && <p className="ev-note">{note}</p>}
      </div>
    )
  }

  return (
    <div className="ev">
      <div className="ev-title">What AI answers say</div>
      <div className="ev-sub">
        {tickedSummary(facts, control.ticked)}.{' '}
        {tick ? 'Tick a fact once your draft covers it. This list is for you: it never changes the score.' : 'You can see the ticks but not change them through this link. The list never changes the score.'}
      </div>
      {control.error && <div className="mt-3"><Notice tone="over">{control.error}</Notice></div>}
      <ul className="ev-parts" aria-label="Facts from AI answers">
        {facts.map((f) => (
          <li key={f.id}>
            <label className="flex items-start gap-2.5">
              <input
                type="checkbox"
                className="mt-0.5 size-4 flex-none accent-(--brand)"
                checked={on.has(f.text)}
                disabled={!tick}
                onChange={(e) => tick?.(f.text, e.target.checked)}
              />
              <span className="min-w-0">
                <span className="block text-[13px]">{f.text}</span>
                <span className="ev-part-note block">{f.sources.map(engineName).join(', ')} · {f.answers} {f.answers === 1 ? 'answer' : 'answers'}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      {note && <p className="ev-note">{note}</p>}
      <p className="ev-note">
        Facts are sentences that at least two answers from ChatGPT, Perplexity, Gemini, Claude and Google’s AI Overview and AI Mode said when the brief was built. Answers vary, so a fact can be worded loosely. Ticks are kept with the draft.
      </p>
    </div>
  )
}
