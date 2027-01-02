// While someone writes on a phone with its keyboard up, the app's header steps back, so the lines being
// written have the room that is left. Said on the page itself, as focus mode does (lib/focus.ts); the
// styles hide it.
import { useEffect, type RefObject } from 'react'

const editable = (el: Element | null) => el instanceof HTMLElement && (el.isContentEditable || el.matches('textarea, input:not([type=checkbox], [type=radio])'))

/** Less than this is left of any phone with its keyboard up, and of one on its side. */
const SHORT = 512

/** `card` is the page being written on, with its bars. */
export function useWriting(card: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const el = card.current
    const seen = window.visualViewport
    if (!el || !seen) return
    const html = document.documentElement
    let timer = 0
    const settle = () => {
      window.clearTimeout(timer)
      const on = document.activeElement
      if (seen.height >= SHORT || !el.contains(on)) delete html.dataset.writing
      // A button over the draft changes nothing: it acts on the draft, and the next tap goes back to it.
      else if (editable(on)) html.dataset.writing = ''
    }
    // Waits for the tap that moved the focus to end: a bar that moves under a finger takes the tap with it.
    const soon = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(settle, 200)
    }
    el.addEventListener('focusin', soon)
    el.addEventListener('focusout', soon)
    seen.addEventListener('resize', settle)
    return () => {
      window.clearTimeout(timer)
      el.removeEventListener('focusin', soon)
      el.removeEventListener('focusout', soon)
      seen.removeEventListener('resize', settle)
      delete html.dataset.writing
    }
  }, [card])
}
