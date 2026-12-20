import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, WORKSPACE_BACK } from './api'

/** `asked` is the request the data answers, and `wanted` the latest one. */
type State<T> = { data: T | null; error: ApiError | null; loading: boolean; asked: number; wanted: number }

/** Load something, and load it again every `every` ms while `every` is set. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], every?: number | null) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true, asked: 0, wanted: 0 })
  const latest = useRef(load)
  latest.current = load
  // Bumped when the deps change. An answer to an earlier request is dropped, so it never lands on top of a newer one.
  const asked = useRef(0)

  const reload = useCallback(async () => {
    const at = asked.current
    try {
      const data = await latest.current()
      if (at === asked.current) setState((s) => ({ ...s, data, error: null, loading: false, asked: at }))
    } catch (e) {
      if (at !== asked.current) return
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

  // Refused because another tab moved the session: loaded again once this tab works in its
  // workspace again. Only a failed load: one that worked is left as it is.
  const moved = state.error?.status === 412
  useEffect(() => {
    if (!moved) return
    const again = () => void reload()
    window.addEventListener(WORKSPACE_BACK, again)
    return () => window.removeEventListener(WORKSPACE_BACK, again)
  }, [moved, reload])

  const set = useCallback((data: T) => setState((s) => ({ ...s, data, error: null, loading: false, asked: s.wanted })), [])
  // Whether the data was loaded for the deps as they are now. Data kept from earlier deps can match
  // what is asked for now and still be out of date: a brief left and come back to, say.
  const { asked: answered, wanted, ...rest } = state
  return { ...rest, fresh: answered === wanted, reload, set }
}
