import { useEffect, useState } from 'react'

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
