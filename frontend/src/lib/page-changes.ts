// What changed between two reads of a page, worked out as History does for a draft (decisions 0131, 0172).
import { runsOf } from './changes'
import type { PageChangePart, PageSaid } from './types'

/** In the order they are shown. */
export const PARTS: Record<PageChangePart, string> = {
  blocked: 'robots.txt', status: 'Status', redirect: 'Redirect', address: 'Address', title: 'Title', description: 'Description',
  headings: 'Headings', text: 'Text', links: 'Links', canonical: 'Canonical', robots: 'Robots',
}

/** A part that is one line of text, as it was and is. */
export function lineOf(said: PageSaid, part: PageChangePart): string {
  if (part === 'blocked') return said.blocked ? 'Doesn’t allow reading it' : 'Allows reading it'
  if (part === 'status') return said.status === null ? 'Not known' : String(said.status)
  if (part === 'headings' || part === 'text' || part === 'links') return ''
  return said[part] || (part === 'robots' || part === 'canonical' || part === 'redirect' ? 'None' : 'Empty')
}

export type Block = { was: string | null; is: string | null } | { same: number }

const blocks = (said: PageSaid, part: PageChangePart): string[] => {
  if (part === 'headings') return (said.headings ?? []).map(([level, text]) => `H${level} ${text}`)
  if (part === 'links') return (said.links ?? []).map(([address, words]) => `${words} → ${address}`)
  return (said.text ?? '').split('\n\n').filter(Boolean)
}

const wordsOf = (text: string) => new Set(text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [])
/** Whether one block is the other edited, by the same measure as History: two fifths of its words. */
function edited(a: string, b: string): boolean {
  const [x, y] = [wordsOf(a), wordsOf(b)]
  const most = Math.max(x.size, y.size)
  let both = 0
  for (const word of x) if (y.has(word)) both++
  return most > 0 && both / most >= 0.4
}

/** The blocks that changed, in page order, with how many were left alone between them. */
export function blocksOf(was: PageSaid, is: PageSaid, part: PageChangePart): Block[] {
  const out: Block[] = []
  let gone: string[] = []
  const flush = () => { out.push(...gone.map((text) => ({ was: text, is: null }))); gone = [] }
  for (const { kind, items } of runsOf(blocks(was, part), blocks(is, part), (b) => b)) {
    if (kind === 'same') {
      flush()
      out.push({ same: items.length })
    } else if (kind === 'removed') gone = items
    else {
      for (const text of items) {
        const at = gone.findIndex((old) => edited(old, text))
        if (at < 0) out.push({ was: null, is: text })
        else {
          // Those before it were taken out, as edited blocks keep their order.
          out.push(...gone.slice(0, at).map((old) => ({ was: old, is: null })), { was: gone[at]!, is: text })
          gone = gone.slice(at + 1)
        }
      }
      flush()
    }
  }
  flush()
  return out
}
