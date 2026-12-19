import { useSyncExternalStore } from 'react'

// A part of the screen someone opened or folded away, remembered per browser like the rest of the look.
const watchers = new Set<() => void>()
// Another tab's choice shows on the next load, as the writer's brief does.
const subscribe = (tell: () => void) => {
  watchers.add(tell)
  return () => watchers.delete(tell)
}
// Where the browser will not store a choice, it is remembered here until the page closes, ahead of
// anything it stored before.
const unstored = new Map<string, boolean>()

function readOpen(key: string, fallback: boolean): boolean {
  const held = unstored.get(key)
  if (held !== undefined) return held
  try {
    const saved = localStorage.getItem(key)
    return saved === null ? fallback : saved === 'open'
  } catch {
    return fallback
  }
}

export function useRememberedOpen(key: string, fallback = true): [boolean, (open: boolean) => void] {
  const open = useSyncExternalStore(subscribe, () => readOpen(key, fallback), () => fallback)
  const set = (next: boolean) => {
    try {
      localStorage.setItem(key, next ? 'open' : 'closed')
      unstored.delete(key)
    } catch {
      // Private windows and full storage refuse.
      unstored.set(key, next)
    }
    for (const tell of watchers) tell()
  }
  return [open, set]
}
