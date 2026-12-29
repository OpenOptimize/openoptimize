/**
 * Moves a scroller so the control that has focus is not under its pinned first column or head. The
 * browser counts a control there as in view, so it leaves it where nobody can see it.
 */
export function uncover(scroller: HTMLElement, control: HTMLElement) {
  const head = scroller.querySelector('thead')
  const pinned = head?.querySelector('th')
  const cell = control.closest('td, th')
  if (!head || !pinned || !cell) return
  const at = control.getBoundingClientRect()
  // The pinned column's own controls move with nothing, and the head's stay at the top.
  if (cell.previousElementSibling) scroller.scrollLeft -= Math.max(0, pinned.getBoundingClientRect().right + 4 - at.left)
  if (!head.contains(cell)) scroller.scrollTop -= Math.max(0, pinned.getBoundingClientRect().bottom + 4 - at.top)
}
