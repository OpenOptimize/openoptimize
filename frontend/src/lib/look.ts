// Light or dark frame, and whether the writing page stays white in dark. Remembered per browser.
export type Look = { theme: 'dark' | 'light'; page: 'white' | 'dark' }

const KEY = 'openoptimize.look'
const fallback: Look = { theme: 'dark', page: 'white' }

export function readLook(): Look {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<Look> | null
    return {
      theme: saved?.theme === 'light' ? 'light' : 'dark',
      page: saved?.page === 'dark' ? 'dark' : 'white',
    }
  } catch {
    return fallback
  }
}

export function applyLook(look: Look = readLook()): void {
  document.documentElement.dataset.theme = look.theme
  document.documentElement.dataset.page = look.page
}

export function saveLook(look: Look): void {
  localStorage.setItem(KEY, JSON.stringify(look))
  applyLook(look)
}
