// Frame theme (follow the device, or always dark or light), whether the writing page is white or dark whichever frame is on, and whether the
// brief's terms are marked in the draft. Remembered per browser.
import { useSyncExternalStore } from 'react'

export type Theme = 'system' | 'dark' | 'light'
export type Look = { theme: Theme; page: 'white' | 'dark'; terms: boolean }

const KEY = 'openoptimize.look'
const fallback: Look = { theme: 'system', page: 'white', terms: false }

export function readLook(): Look {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Look> | null
    return {
      theme: saved?.theme === 'light' || saved?.theme === 'dark' ? saved.theme : 'system',
      page: saved?.page === 'dark' ? 'dark' : 'white',
      terms: saved?.terms === true,
    }
  } catch {
    return fallback
  }
}

const DEVICE_DARK = '(prefers-color-scheme: dark)'

// The styles only know dark and light, so System is settled here, on <html data-theme>.
export function resolveTheme(theme: Theme, deviceDark: boolean): 'dark' | 'light' {
  return theme === 'system' ? (deviceDark ? 'dark' : 'light') : theme
}

let watching = false

export function applyLook(look: Look = readLook()): void {
  document.documentElement.dataset.theme = resolveTheme(look.theme, window.matchMedia(DEVICE_DARK).matches)
  document.documentElement.dataset.page = look.page
  if (watching) return
  watching = true
  // Follows the device live. Reads the saved choice each time, so a later change is honoured.
  window.matchMedia(DEVICE_DARK).addEventListener('change', () => applyLook(current ?? readLook()))
}

// The account menu and the editor both change the look; each follows the other.
const watchers = new Set<() => void>()
let current: Look | null = null

export function saveLook(look: Look): void {
  localStorage.setItem(KEY, JSON.stringify(look))
  current = look
  applyLook(look)
  for (const tell of watchers) tell()
}

export function useLook(): [Look, (look: Look) => void] {
  const look = useSyncExternalStore(
    (tell) => {
      watchers.add(tell)
      return () => watchers.delete(tell)
    },
    () => (current ??= readLook()),
  )
  return [look, saveLook]
}
