// Light or dark frame, whether the writing page is white or dark whichever frame is on, and whether the
// brief's terms are marked in the draft. Remembered per browser.
import { useSyncExternalStore } from 'react'

export type Look = { theme: 'dark' | 'light'; page: 'white' | 'dark'; terms: boolean }

const KEY = 'openoptimize.look'
const fallback: Look = { theme: 'dark', page: 'white', terms: false }

export function readLook(): Look {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Look> | null
    return {
      theme: saved?.theme === 'light' ? 'light' : 'dark',
      page: saved?.page === 'dark' ? 'dark' : 'white',
      terms: saved?.terms === true,
    }
  } catch {
    return fallback
  }
}

export function applyLook(look: Look = readLook()): void {
  document.documentElement.dataset.theme = look.theme
  document.documentElement.dataset.page = look.page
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
