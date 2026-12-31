import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'

/** Names the browser tab after the screen, so tabs and screen readers can tell screens apart. */
export function useTitle(title: string | undefined) {
  useEffect(() => {
    document.title = title ? `${title} · OpenOptimize` : 'OpenOptimize'
    return () => {
      document.title = 'OpenOptimize'
    }
  }, [title])
}

/** Sent when the phone's menu drawer opens, so the brief's drawer steps aside rather than stay beneath it. */
export const MENU_OPENED = 'openoptimize:menu-opened'

/**
 * True while the window is narrower than `px`. The same range and unit as Tailwind's `max-sm:` and
 * the like (rem, against the browser's own text size), so a zoomed window or a larger default text
 * size never gets one half of each layout.
 */
export function useNarrow(px: number) {
  const query = `(width < ${px / 16}rem)`
  const [narrow, setNarrow] = useState(() => typeof matchMedia === 'function' && matchMedia(query).matches)
  useEffect(() => {
    if (typeof matchMedia !== 'function') return
    const media = matchMedia(query)
    const change = () => setNarrow(media.matches)
    change()
    media.addEventListener('change', change)
    return () => media.removeEventListener('change', change)
  }, [query])
  return narrow
}

/**
 * What a list is asked for, kept in the address. An empty value is taken out, and anything but opening
 * or closing a row goes back to the first page. Changes start from the address itself: the router's own setter starts
 * from the last one drawn, so of two made before the screen caught up only the second would stick.
 */
export function useAddress() {
  const [params, setParams] = useSearchParams()
  const change = (next: Record<string, string | undefined>) => {
    const now = new URLSearchParams(window.location.search)
    for (const [key, value] of Object.entries(next)) {
      if (value) now.set(key, value)
      else now.delete(key)
    }
    if (!('page' in next) && Object.keys(next).some((key) => key !== 'open')) now.delete('page')
    setParams(now, { replace: true })
  }
  return [params, change] as const
}

/** A switch this browser remembers. */
export function useKept(key: string, start = false): [boolean, () => void] {
  const [on, setOn] = useState(() => {
    try {
      return (localStorage.getItem(key) ?? (start ? 'on' : 'off')) !== 'off'
    } catch {
      return start
    }
  })
  return [on, () => {
    setOn(!on)
    try {
      localStorage.setItem(key, on ? 'off' : 'on')
    } catch {
      // Not kept for next time. It still holds until the page is left.
    }
  }]
}
