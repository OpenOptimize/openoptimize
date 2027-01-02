import { useEditorState, type Editor } from '@tiptap/react'
import { CaseSensitive, ChevronDown, ChevronUp, Replace, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { replaceAll, replaceOne, setFind, stateOf } from '@/lib/find'
import { Button } from './ui/button'
import { Input } from './ui/input'

/** Find and replace for the draft. Closing it clears the marks it made. */
export function FindBar({ editor, canReplace, onClose }: { editor: Editor; canReplace: boolean; onClose: () => void }) {
  const [replacement, setReplacement] = useState('')
  // On a phone it takes a second row, and the keyboard leaves no room for one nobody asked for.
  const [replacing, setReplacing] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const find = useEditorState({ editor, selector: ({ editor: e }) => stateOf(e.state) })

  useEffect(() => {
    // Start from the selected words, as a browser's own find does.
    const { from, to } = editor.state.selection
    const picked = editor.state.doc.textBetween(from, to, ' ')
    if (picked && !picked.includes('\n')) editor.view.dispatch(setFind(editor.state.tr, { query: picked, index: 0 }))
    input.current?.focus()
    input.current?.select()
    return () => {
      if (!editor.isDestroyed) editor.view.dispatch(setFind(editor.state.tr, { query: '', index: 0 }))
    }
  }, [editor])

  const show = () => requestAnimationFrame(() => editor.view.dom.querySelector('.found-current:not(.link-spot)')?.scrollIntoView({ block: 'center' }))
  const step = (by: number) => {
    editor.view.dispatch(setFind(editor.state.tr, { index: find.index + by }))
    show()
  }
  const swap = (all: boolean) => {
    const tr = all ? replaceAll(editor.state, replacement) : replaceOne(editor.state, replacement)
    if (tr) editor.view.dispatch(tr)
    show()
  }
  const count = !find.query ? '' : find.found.length ? `${find.index + 1} of ${find.found.length}` : 'No matches'

  return (
    <div
      role="search"
      aria-label="Find in draft"
      className="flex flex-none flex-wrap items-center gap-1.5 border-b px-3 py-1.5 text-[13px] max-sm:gap-x-1"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          // Handled: in focus mode, the same Escape must not also close the next thing.
          e.preventDefault()
          onClose()
          editor.commands.focus()
        }
      }}
    >
      <Input
        ref={input}
        aria-label="Find"
        placeholder="Find"
        value={find.query}
        className="h-[30px] w-52 small:w-16 small:min-w-16 small:flex-1"
        onChange={(e) => {
          editor.view.dispatch(setFind(editor.state.tr, { query: e.target.value, index: 0 }))
          show()
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') step(e.shiftKey ? -1 : 1)
        }}
      />
      <span className="w-[76px] flex-none text-[12.5px] text-muted-foreground max-sm:w-auto" role="status">{count}</span>
      <button type="button" className="tool" aria-label="Previous match" title="Previous match (Shift+Enter)" disabled={!find.found.length} onClick={() => step(-1)}><ChevronUp className="size-4" /></button>
      <button type="button" className="tool" aria-label="Next match" title="Next match (Enter)" disabled={!find.found.length} onClick={() => step(1)}><ChevronDown className="size-4" /></button>
      <button type="button" className="tool" aria-label="Match case" title="Match case" aria-pressed={find.matchCase} onClick={() => editor.view.dispatch(setFind(editor.state.tr, { matchCase: !find.matchCase, index: 0 }))}><CaseSensitive className="size-4" /></button>
      {canReplace && <button type="button" className="tool hidden small:grid" aria-label="Toggle replace" title="Toggle replace" aria-expanded={replacing} onClick={() => setReplacing(!replacing)}><Replace className="size-4" /></button>}
      {canReplace && (
        <div className={`contents ${replacing ? 'small:order-last small:flex small:basis-full small:items-center small:gap-1.5' : 'small:hidden'}`}>
          <Input aria-label="Replace with" placeholder="Replace with" value={replacement} className="ml-2 h-[30px] w-52 small:ml-0 small:w-16 small:min-w-16 small:flex-1" onChange={(e) => setReplacement(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') swap(false) }} />
          <Button size="sm" variant="outline" disabled={!find.found.length} onClick={() => swap(false)}>Replace</Button>
          <Button size="sm" variant="outline" disabled={!find.found.length} onClick={() => swap(true)}>Replace all</Button>
        </div>
      )}
      <button type="button" className="tool ml-auto" aria-label="Close find" title="Close (Esc)" onClick={onClose}><X className="size-4" /></button>
    </div>
  )
}
