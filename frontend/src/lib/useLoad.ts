import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

/** `asked` is the request the data answers, and `wanted` the latest one. */
type State<T> = { data: T | null; error: ApiError | null; loading: boolean; asked: number; wanted: number }

/** Load something, and load it again every `every` ms while `every` is set. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], every?: number | null) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true, asked: 0, wanted: 0 })
  const latest = useRef(load)
  latest.current = load
  // Bumped when the deps change. An answer to an earlier request is dropped, so it never lands on top of a newer one.
  const asked = useRef(0)
  // Each request's own number, and the newest whose answer is shown: with `every`, two can overlap.
  const sent = useRef(0)
  const shown = useRef(0)
  // The deps the data on screen answers.
  const answered = useRef(0)

  const reload = useCallback(async () => {
    const at = asked.current
    const number = ++sent.current
    try {
      const data = await latest.current()
      if (at !== asked.current || number < shown.current) return
      shown.current = number
      answered.current = at
      setState((s) => ({ ...s, data, error: null, loading: false, asked: at }))
    } catch (e) {
      if (at !== asked.current || number < shown.current) return
      const error = e instanceof ApiError ? e : new ApiError(0, 'Something went wrong. Try again.')
      setState((s) => ({ ...s, error, loading: false }))
    }
  }, [])

  useEffect(() => {
    const at = ++asked.current
    setState((s) => ({ ...s, loading: true, wanted: at }))
    void reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  useEffect(() => {
    if (!every) return
    const timer = window.setInterval(() => void reload(), every)
    return () => window.clearInterval(timer)
  }, [every, reload])

  const set = useCallback((data: T) => {
    // A request already on its way was asked before this, and would undo it. Not one for
    // something else to show, which has to land.
    if (answered.current === asked.current) shown.current = ++sent.current
    setState((s) => ({ ...s, data, error: null, loading: false, asked: s.wanted }))
  }, [])
  // Whether the data was loaded for the deps as they are now. Data kept from earlier deps can match
  // what is asked for now and still be out of date: a brief left and come back to, say.
  const { asked: loaded, wanted, ...rest } = state
  return { ...rest, fresh: loaded === wanted, reload, set }
}
