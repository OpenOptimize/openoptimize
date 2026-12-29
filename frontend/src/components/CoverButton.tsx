import { useState, type ReactNode } from 'react'
import type { Editor } from '@tiptap/react'
import { ListCheck, ListPlus } from 'lucide-react'
import { addToCover, isCovered } from '@/lib/cover'

/** The instructions as the outline writes to them. `adding` runs just before a line goes in. */
export type CoverInto = { editor: Editor; frozen: boolean; adding: () => void }

const FROZEN = 'The instructions changed somewhere else. Reload the page before adding to them.'
const REFUSED = 'That could not be added to the instructions. Try again.'

type Cover = { has: (text: string) => boolean; frozen: boolean; add: (text: string) => void; notes: ReactNode }

/** What the outline's rows share: which lines are in already, adding one, and saying how it went. */
export function useCover(into: CoverInto | undefined, lines: string): Cover {
  const set = new Set(lines.split('\n'))
  // Counted, so the same words said twice are announced twice.
  const [said, setSaid] = useState({ text: '', n: 0 })
  const [failed, setFailed] = useState(false)
  const say = (text: string) => setSaid((old) => ({ text, n: old.n + 1 }))
  const has = (text: string) => Boolean(into) && isCovered(set, text)
  const add = (text: string) => {
    if (!into) return
    setFailed(false)
    if (has(text)) return say(`Already in the instructions: ${text}`)
    if (into.frozen) return say(FROZEN)
    into.adding()
    const result = addToCover(into.editor, text)
    if (result === 'refused') setFailed(true)
    say(result === 'added' ? `Added to the instructions: ${text}` : result === 'there' ? `Already in the instructions: ${text}` : '')
  }
  const notes = into ? (
    <>
      <span className="sr-only" role="status" data-testid="cover-said"><span key={said.n}>{said.text}</span></span>
      {into.frozen && <p className="mt-2 text-[12.5px] text-over">{FROZEN}</p>}
      {failed && <p className="mt-2 text-[12.5px] text-over" role="alert">{REFUSED}</p>}
    </>
  ) : null
  return { has, frozen: Boolean(into?.frozen), add, notes }
}

/** "Add to instructions" on one row. It stays in place and focusable once used, so the keyboard keeps its spot. */
export function CoverButton({ cover, text }: { cover: Cover; text: string }) {
  const there = cover.has(text)
  const off = there || cover.frozen
  const label = there ? 'Already in the instructions' : 'Add to instructions'
  return (
    <button
      type="button"
      className="grid size-6 flex-none place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground aria-disabled:cursor-default aria-disabled:opacity-50"
      aria-label={`${label}: ${text}`}
      aria-disabled={off}
      title={cover.frozen && !there ? FROZEN : label}
      onClick={() => cover.add(text)}
    >
      {there ? <ListCheck className="size-3.5" /> : <ListPlus className="size-3.5" />}
    </button>
  )
}
