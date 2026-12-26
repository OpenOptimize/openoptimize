// Which copy of a writer's brief this browser last had on screen, so a new one opens by itself once
// and a later change can be pointed out. Remembered per browser, like the rest of the look.
const KEY = 'openoptimize.brief-read.'
// Where the browser will not store it, it is remembered here until the page closes.
const unstored = new Map<string, number>()

/** The revision last read here, or null for one never opened in this browser. */
export function readRevision(id: string): number | null {
  const held = unstored.get(id)
  if (held !== undefined) return held
  try {
    const saved = localStorage.getItem(KEY + id)
    return saved !== null && /^\d+$/.test(saved) ? Number(saved) : null
  } catch {
    return null
  }
}

export function markRead(id: string, revision: number) {
  try {
    localStorage.setItem(KEY + id, String(revision))
    unstored.delete(id)
  } catch {
    // Private windows and full storage refuse.
    unstored.set(id, revision)
  }
}

/** A save made here over a copy that had been read: the new copy is this person's own, so it is read too. */
export function carryRead(id: string, from: number, to: number) {
  if (readRevision(id) === from) markRead(id, to)
}
