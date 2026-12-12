import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

type State<T> = { data: T | null; error: ApiError | null; loading: boolean }

/** Load something, and load it again every `every` ms while `every` is set. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[], every?: number | null) {
  const [state, setState] = useState<State<T>>({ data: null, error: null, loading: true })
  const latest = useRef(load)
  latest.current = load

  const reload = useCallback(async () => {
    try {
      const data = await latest.current()
      setState({ data, error: null, loading: false })
    } catch (e) {
      const error = e instanceof ApiError ? e : new ApiError(0, 'Something went wrong. Try again.')
      setState((s) => ({ data: s.data, error, loading: false }))
    }
  }, [])

  useEffect(() => {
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
