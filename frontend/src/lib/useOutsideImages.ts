import { useCallback, useEffect, useRef } from 'react'

type Images = Record<string, string>

/**
 * Each image's address for a copy made outside the app, for one brief or one share link:
 * those the page loaded with, and any learned since, from an upload or a save.
 *
 * Kept apart for each brief and each link, so moving from one to another never carries an
 * address across, nor does an answer that arrives after the page has moved on.
 */
export function useOutsideImages(scope: string, loaded: Images | undefined) {
  const byScope = useRef(new Map<string, { loaded: Images; learned: Images }>())
  const entry = useCallback((at: string) => {
    let found = byScope.current.get(at)
    if (!found) {
      found = { loaded: {}, learned: {} }
      byScope.current.set(at, found)
    }
    return found
  }, [])
  useEffect(() => {
    if (loaded) entry(scope).loaded = loaded
  }, [entry, scope, loaded])
  const known = useCallback((): Images => {
    const found = entry(scope)
    return { ...found.loaded, ...found.learned }
  }, [entry, scope])
  /** A function for this scope alone: what it learns later still goes to this scope. */
  const learn = useCallback((images: Images | null | undefined) => {
    if (!images) return
    const found = entry(scope)
    found.learned = { ...found.learned, ...images }
  }, [entry, scope])
  return { known, learn }
}
