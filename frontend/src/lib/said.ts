// Small choices beside the draft, each saved by itself as it is made: what an AI answer says, or a page to skip.
import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

/**
 * What a person said about the facts, saved apart from the draft's text. A change shows at once and is
 * sent in the order it was made, one after another, so a quick change of mind cannot land the wrong way
 * round. Only the answer to the latest is shown; one that fails puts back what the server last said.
 */
export function useSaid<S, C>(initial: S, send: ((facts: string[], change: C) => Promise<S>) | undefined, apply: (now: S, facts: string[], change: C) => S, unsaved: string) {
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
    /** One is on its way. One that failed has been put back on the screen, so nothing waits for it. */
    sending: () => waiting.current > 0,
    pending: () => !dropped.current && (waiting.current > 0 || failed.current),
    discard: () => { dropped.current = true },
  }))
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (saver.pending()) e.preventDefault() }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [saver])
  /** What the server has now, unless a change is still on its way to it. */
  const reset = useCallback((next: S) => {
    if (waiting.current) return
    confirmed.current = next
    failed.current = false
    setError('')
    setSaid(next)
  }, [])
  return { said, say: send ? say : undefined, error, saver, reset }
}
