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

/**
 * True while the window is narrower than `px`. The same range as Tailwind's `max-sm:` and the
 * like, so a zoomed window a fraction of a pixel under a width never gets one half of each layout.
 */
export function useNarrow(px: number) {
  const query = `(width < ${px}px)`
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
