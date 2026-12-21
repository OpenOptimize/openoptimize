// Focus mode on the editor screen (decision 0064): the frame steps back and the page fills the window.
import { useSyncExternalStore } from 'react'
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
// or a shared link's header) to step back. Set by the editor while it is on the screen, so leaving
// the editor puts the frame back.
let focusing = false
const watchers = new Set<() => void>()

export function setFocusing(on: boolean): void {
  if (focusing === on) return
  focusing = on
  for (const tell of watchers) tell()
}

export function useFocusing(): boolean {
  return useSyncExternalStore(
    (tell) => {
      watchers.add(tell)
      return () => watchers.delete(tell)
    },
    () => focusing,
    () => false,
  )
}
