import { useRef, useState } from 'react'
import { api, ApiError } from './api'
import { useLoad } from './useLoad'

/** Something at `path` that work in the background changes: it is looked at again every few seconds
 * while `isWorking` says so. `change` sends a change and shows what it answers. */
export function useWatched<T>(path: string, isWorking: (state: T) => boolean) {
  const [working, setWorking] = useState(false)
  // When a change's answer was lost: it looks again until a look sent after that is answered.
  const [unsure, setUnsure] = useState(0)
  // The latest answer, and when it was asked for: an earlier look, answered late, says what is no longer so.
  const sent = useRef(0)
  const latest = useRef<{ at: number; state: T } | null>(null)
  const { data, error, loading, set, reload } = useLoad(async () => {
    const at = ++sent.current
    const state = await api.get<T>(path)
    if (!latest.current || latest.current.at < at) latest.current = { at, state }
    setUnsure((since) => (at > since ? 0 : since))
    return latest.current.state
  }, [path], working || unsure > 0 ? 3000 : null)
  const change = async (ask: () => Promise<T>) => {
    const at = ++sent.current
    try {
      const state = await ask()
      // It was cut off on the way back.
      if (!state) throw new ApiError(0, 'Cannot reach OpenOptimize. Check your connection.')
      if (!latest.current || latest.current.at < at) {
        latest.current = { at: ++sent.current, state }
        set(state)
      }
    } catch (e) {
      // A refusal is an answer: nothing changed.
      if (!(e instanceof ApiError) || e.status === 0 || e.status >= 500) setUnsure(sent.current)
      throw e
    } finally {
      // Looks sent before this answer say what was so before, or may already know more, and an answer
      // that was lost may still have changed something. So one is always sent after it.
      void reload()
    }
  }
  const checking = data ? isWorking(data) : false
  if (checking !== working) setWorking(checking)
  return { data, error, loading, reload, change, working, unsure: unsure > 0 }
}
