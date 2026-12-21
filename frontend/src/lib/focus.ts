// Focus mode on the editor screen (decision 0064): the frame steps back and the page fills the window.
import { useLayoutEffect, useSyncExternalStore } from 'react'
import { useRememberedOpen } from './remember'

/** Remembered per browser, beside the look. Only the editor reads it: every other screen keeps its menu. */
export const FOCUS_KEY = 'openoptimize.focus'

export function useFocusMode(): [boolean, (on: boolean) => void] {
  return useRememberedOpen(FOCUS_KEY, false)
}

/** Said once, through the editor bar's status region, when focus mode is turned on or off. */
export function focusMessage(on: boolean): string {
  return on ? 'Focus mode on. Press Escape to leave.' : 'Focus mode off.'
}

/** ⌘ on a Mac, Ctrl elsewhere. */
export const MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

/** Focus mode's shortcut: ⌘ Shift \ on a Mac, Ctrl Shift \ elsewhere. */
export const FOCUS_KEYS = MAC ? '⌘⇧\\' : 'Ctrl+Shift+\\'

export function isFocusShortcut(e: Pick<KeyboardEvent, 'key' | 'code' | 'metaKey' | 'ctrlKey' | 'shiftKey' | 'altKey'>, mac = MAC): boolean {
  const mod = mac ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey
  if (!mod || !e.shiftKey || e.altKey) return false
  // By the character the layout gives, which Shift turns into | on most; by where the key sits only when
  // no character comes with it, as the menu's shortcut does (a UK keyboard's # sits where a US one has \).
  if (e.key === '\\' || e.key === '|') return true
  return e.key.length !== 1 && (e.code === 'Backslash' || e.code === 'IntlBackslash')
}

// Whether the screen showing now is in focus mode, for the frame around it (the app bar and menu,
// or a shared link's header) to step back. Held by the editor while it is on the screen, so leaving
// the editor puts the frame back; and by the editor's screen while it loads, so the frame does not
// show for a moment and then go. Counted, as the two can overlap for a render.
let holders = 0
const watchers = new Set<() => void>()
const focusing = () => holders > 0

function hold(by: 1 | -1): void {
  const was = focusing()
  holders += by
  if (focusing() === was) return
  // Also on the page itself, set before it is painted: the frame reads the store only once it is
  // listening, which on a first load is after the first paint.
  if (focusing()) document.documentElement.dataset.focus = ''
  else delete document.documentElement.dataset.focus
  for (const tell of watchers) tell()
}

/** Keeps the frame out of the way while `on`, and for no longer than the caller is on the screen. */
export function useFocusFrame(on: boolean): void {
  useLayoutEffect(() => {
    if (!on) return
    hold(1)
    return () => hold(-1)
  }, [on])
}

export function useFocusing(): boolean {
  return useSyncExternalStore(
    (tell) => {
      watchers.add(tell)
      return () => watchers.delete(tell)
    },
    focusing,
    () => false,
  )
}
