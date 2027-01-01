import { useEffect, useSyncExternalStore } from 'react'
import { api } from './api'
import { count, shown } from './sites'
import type { AlertCount, AlertFigure, AlertSeverity } from './types'

export const LEVELS: Record<AlertSeverity, string> = { look: 'Needs a look', watch: 'Watch', good: 'Good news' }

// How many are open for each site, held once: the menu shows them on every screen, and dealing with one
// changes them at once. Null until known, and for someone who may not see alerts.
let held: Record<string, AlertCount> | null = null
let asked = 0
const watchers = new Set<() => void>()
const subscribe = (tell: () => void) => {
  watchers.add(tell)
  return () => watchers.delete(tell)
}
function hold(next: typeof held) {
  held = next
  for (const tell of watchers) tell()
}

/** Look again. A failure keeps what was there: the menu is no place for an error. */
export async function loadCounts() {
  const at = ++asked
  try {
    const found = await api.get<AlertCount[] | null>('/alerts/counts')
    if (at === asked) hold(Object.fromEntries((found ?? []).map((c) => [c.site, c])))
  } catch {
    // Kept.
  }
}

const EVERY = 5 * 60_000
/** For the menu, which is always there. New alerts come with new days of data, so now and then is enough. */
export function useLoadCounts(workspace: string, on: boolean) {
  useEffect(() => {
    asked++
    hold(null)
    if (!on) return
    void loadCounts()
    const timer = window.setInterval(() => { if (!document.hidden) void loadCounts() }, EVERY)
    return () => window.clearInterval(timer)
  }, [workspace, on])
}

/** Those worth doing something about: good news waits to be read. */
export const pressing = (c: AlertCount | undefined) => (c ? c.look + c.watch : 0)
export const useCounts = () => useSyncExternalStore(subscribe, () => held, () => null)

export const figure = (value: number | null, unit: string) => (value === null ? '–' : unit === 'position' ? shown(value, 'position') : `${count(value)}${unit}`)
/** Null when it isn't known, or the check doesn't say which way is better: a rise in errors is no good news. */
export const better = (f: AlertFigure) => (f.now === null || f.before === null || f.now === f.before || !f.better ? null : (f.better === 'more') === (f.now > f.before))
