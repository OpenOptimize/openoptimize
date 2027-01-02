import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

/** `asked` is the request the data answers, and `wanted` the latest one. */
type State<T> = { data: T | null; error: ApiError | null; failed: number; loading: boolean; asked: number; wanted: number }

/** Load something, and load it again every `every` ms while `every` is set, unless it answers 404. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], every?: number | null) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, failed: 0, loading: true, asked: 0, wanted: 0 })
  const latest = useRef(load)
  latest.current = load
  // Bumped when the deps change. An answer to an earlier request is dropped, so it never lands on top of a newer one.
  const asked = useRef(0)
  // Each request's own number, and the newest whose answer is shown: with `every`, two can overlap.
  const sent = useRef(0)
  const shown = useRef(0)
  // The deps the data on screen answers.
  const answered = useRef(0)

  /** False when it could not be loaded. */
  const reload = useCallback(async (): Promise<boolean> => {
    const at = asked.current
    const number = ++sent.current
    try {
      const data = await latest.current()
      if (at !== asked.current || number < shown.current) return true
      shown.current = number
      answered.current = at
      setState((s) => ({ ...s, data, error: null, loading: false, asked: at }))
      return true
    } catch (e) {
      if (at !== asked.current || number < shown.current) return true
      const error = e instanceof ApiError ? e : new ApiError(0, 'Couldn’t load this. Check your connection and try again.')
      setState((s) => ({ ...s, error, failed: at, loading: false }))
      return false
    }
  }, [])

  useEffect(() => {
    const at = ++asked.current
    setState((s) => ({ ...s, loading: true, wanted: at }))
    void reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  // What is not there will not turn up by asking again, and each ask of a dead shared link counts
  // against the visitor. Other failures may pass, so they are still asked about.
  const gone = state.error?.status === 404 && state.failed === state.wanted
  useEffect(() => {
    if (!every || gone) return
    const timer = window.setInterval(() => void reload(), every)
    return () => window.clearInterval(timer)
  }, [every, gone, reload])

  const set = useCallback((data: T) => {
    // A request already on its way was asked before this, and would undo it. Not one for
    // something else to show, which has to land.
    if (answered.current === asked.current) shown.current = ++sent.current
    setState((s) => ({ ...s, data, error: null, loading: false, asked: s.wanted }))
  }, [])
  /** Changes part of what is shown, whatever that is by now, for an answer that holds only that part. */
  const change = useCallback((part: (data: T) => T) => {
    if (answered.current === asked.current) shown.current = ++sent.current
    setState((s) => (s.data === null ? s : { ...s, data: part(s.data) }))
  }, [])
  // Whether the data was loaded for the deps as they are now. Data kept from earlier deps can match
  // what is asked for now and still be out of date: a brief left and come back to, say.
  const { asked: loaded, wanted, failed: _, ...rest } = state
  return { ...rest, fresh: loaded === wanted, reload, set, change }
}
