import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

type State<T> = { data: T | null; error: ApiError | null; loading: boolean }

/** Load something, and load it again every `every` ms while `every` is set. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], every?: number | null) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true })
  const latest = useRef(load)
  latest.current = load
  // Bumped when the deps change. An answer to an earlier request is dropped, so it never lands on top of a newer one.
  const asked = useRef(0)

  const reload = useCallback(async () => {
    const at = asked.current
    try {
      const data = await latest.current()
      if (at === asked.current) setState({ data, error: null, loading: false })
    } catch (e) {
      if (at !== asked.current) return
      const error = e instanceof ApiError ? e : new ApiError(0, 'Something went wrong. Try again.')
      setState((s) => ({ data: s.data, error, loading: false }))
    }
  }, [])

  useEffect(() => {
    asked.current++
    setState((s) => ({ ...s, loading: true }))
    void reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  useEffect(() => {
    if (!every) return
    const timer = window.setInterval(() => void reload(), every)
    return () => window.clearInterval(timer)
  }, [every, reload])

  const set = useCallback((data: T) => setState({ data, error: null, loading: false }), [])
  return { ...state, reload, set }
}
