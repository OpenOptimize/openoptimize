// Selecting an image opens its settings and closes another image's, so everything below that one moves.
// Browsers differ in what they do about it, and some bring the start of the text into view instead.
// The image pressed stays where it was pressed.

const scrollerOf = (el: HTMLElement): HTMLElement | null => {
  for (let up = el.parentElement; up; up = up.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(up).overflowY) && up.scrollHeight > up.clientHeight) return up
  }
  return null
}

/** How long after the press is let go the editor may still be changing around the image, in ms. */
const SETTLES = 300

/** The person has taken over, or a menu or drag has, after which no release may come. */
const STOPS = ['wheel', 'touchmove', 'keydown', 'dragstart', 'contextmenu', 'pointerdown'] as const

/** The longest a press is held for, in ms. */
const LONGEST = 3000

let last = () => {}

/** Keeps `el` at its height on the screen from a press on it until the editor has settled, or until the person scrolls. */
export function holdInPlace(el: HTMLElement): void {
  // Only the image pressed last is held.
  last()
  const scroller = scrollerOf(el)
  if (!scroller) return
  const at = el.getBoundingClientRect().top
  let until = performance.now() + LONGEST
  let frame = 0
  const stop = () => {
    cancelAnimationFrame(frame)
    for (const type of STOPS) window.removeEventListener(type, stop, true)
    for (const type of ['pointerup', 'pointercancel'] as const) window.removeEventListener(type, release, true)
  }
  last = stop
  const release = () => { until = performance.now() + SETTLES }
  const step = () => {
    if (!el.isConnected || performance.now() > until) return stop()
    const moved = el.getBoundingClientRect().top - at
    if (Math.abs(moved) >= 1) scroller.scrollTop += moved
    frame = requestAnimationFrame(step)
  }
  for (const type of STOPS) window.addEventListener(type, stop, { capture: true, passive: true })
  for (const type of ['pointerup', 'pointercancel'] as const) window.addEventListener(type, release, true)
  frame = requestAnimationFrame(step)
}
