import { useCallback, useEffect, useRef, useState } from 'react'
import { Check } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { ago } from '@/lib/format'
import type { DoneInfo } from '@/lib/types'

/** Marks a draft done, or undoes it. Set only where this person may change the draft. */
/** `revision` is the draft's revision the person is looking at, sent when marking it done. */
export type DoneControl = { set: (done: boolean, revision?: number) => Promise<{ done: DoneInfo | null }> }

/** What the header knows: who marked it and when, and whether the draft changed since. */
export function useDone(initial: DoneInfo | null | undefined, fresh: unknown, control: DoneControl | undefined, settle: () => Promise<number | null>) {
  const [done, setDone] = useState<DoneInfo | null>(initial ?? null)
  // Another tab can mark it or undo it: each answer from the server, whatever it says, is followed.
  useEffect(() => { setDone(initial ?? null) }, [fresh])
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  // Every change to the draft, counted: one made while the request is on its way still counts as after it.
  const edits = useRef(0)
  const edited = useCallback(() => {
    edits.current += 1
    setDone((d) => (d && !d.edited_since ? { ...d, edited_since: true } : d))
  }, [])
  const toggle = async () => {
    if (!control || busy) return
    setBusy(true)
    setProblem(null)
    try {
      let revision: number | undefined
      if (!done) {
        // What is written is saved first, so the draft that is marked is the one on the screen.
        const saved = await settle()
        if (saved === null) {
          setProblem('Your changes are not saved yet, so it was not marked done. Try again once they are.')
          return
        }
        revision = saved
      }
      const seen = edits.current
      const next = (await control.set(!done, revision)).done
      setDone(next && edits.current !== seen ? { ...next, edited_since: true } : next)
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Could not change that. Try again.')
    } finally {
      setBusy(false)
    }
  }
  return { done, busy, problem, edited, toggle, canChange: Boolean(control) }
}

type State = ReturnType<typeof useDone>

/** Who marked it and when, and whether the draft changed since. Nothing while it is not done. */
export function DoneNote({ state }: { state: State }) {
  const { done, problem } = state
  if (!done && !problem) return null
  // A row of its own under the header, so the keyword and the save state keep their room.
  return (
    <div className="flex flex-none flex-wrap items-center gap-x-2 border-b px-4 py-1.5 text-[12.5px] text-muted-foreground max-sm:px-3" role="status">
      {done && (
        <span data-testid="done-status" title={new Date(done.at).toLocaleString('en-AU')}>
          <span className="font-medium text-good">Done</span> · {done.by}, {ago(done.at)}
          {done.edited_since && <span> · Edited since done</span>}
        </span>
      )}
      {problem && <span className="text-over" role="alert">{problem}</span>}
    </div>
  )
}

/** The button that marks the draft done, and undoes it. */
export function DoneButton({ state }: { state: State }) {
  const { done, busy, toggle, canChange } = state
  if (!canChange) return null
  // Pressing it again undoes it, even once the draft was edited: it stays done until then.
  const undo = done !== null
  const label = undo ? 'Done' : 'Mark as done'
  return (
    <button
      type="button"
      disabled={busy}
      aria-pressed={undo}
      title={undo ? 'Undo done' : label}
      onClick={() => void toggle()}
      className={`flex h-8 flex-none items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 text-[13px] font-medium hover:bg-accent disabled:opacity-60 max-sm:px-2 ${undo ? 'text-good' : ''}`}
    >
      <Check className="size-3.5" aria-hidden />
      <span className="max-xl:sr-only">{label}</span>
    </button>
  )
}
