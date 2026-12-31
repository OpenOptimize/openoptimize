// Pages that moved: what someone pasted, as pairs of addresses (decision 0174).
export type Pair = { old: string; new: string }

// A redirect's status in a column of its own, which lists of redirects have after either address.
const STATUS = /[\s,;]+["']?30[12378]["']?[\s,;]*$/
/** How many go in one request. */
export const AT_ONCE = 100

/** A pair on each line, as a spreadsheet or a list of redirects has them. A line that isn't one is
 * given back by its number. */
export function pairsOf(text: string): { pairs: Pair[]; wrong: number[] } {
  const pairs: Pair[] = []
  const wrong: number[] = []
  text.split('\n').forEach((line, n) => {
    if (!line.trim()) return
    // A comma or a semicolon can be part of an address, so it only divides them where a new one begins.
    const parts = line.trim().split(/(?:\s*[,;]\s*|\s+)(?=["']?(?:https?:\/\/|\/))/i).map((part) => part.replace(STATUS, '').replace(/^["']|["',;]$/g, '')).filter(Boolean)
    if (parts.length === 2) pairs.push({ old: parts[0]!, new: parts[1]! })
    else wrong.push(n + 1)
  })
  return { pairs, wrong }
}
