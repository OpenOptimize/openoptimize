import { useEditorState, type Editor as TEditor } from '@tiptap/react'
import { Bold, ChevronDown, ChevronRight, Italic, List, ListOrdered } from 'lucide-react'
import { useSyncExternalStore } from 'react'
import { isBlank } from '@/lib/writer-brief'
import { Draft, EditLink, ToolButton, type Tool } from './Editor'

// Open or folded away, remembered per browser like the rest of the look.
const KEY = 'openoptimize.writer-brief'
const watchers = new Set<() => void>()
// Where the browser will not store a choice, it is remembered here until the page closes, ahead of
// anything it stored before.
let unstored: boolean | null = null
const readOpen = () => {
  if (unstored !== null) return unstored
  try {
    return localStorage.getItem(KEY) !== 'closed'
  } catch {
    return true
  }
}
export function useWriterBriefOpen(): [boolean, (open: boolean) => void] {
  const open = useSyncExternalStore((tell) => { watchers.add(tell); return () => watchers.delete(tell) }, readOpen)
  const set = (next: boolean) => {
    try {
      localStorage.setItem(KEY, next ? 'open' : 'closed')
      unstored = null
    } catch {
      // Private windows and full storage refuse.
      unstored = next
    }
    for (const tell of watchers) tell()
  }
  return [open, set]
}

function Tools({ editor }: { editor: TEditor }) {
  const at = useEditorState({
    editor,
    selector: ({ editor: e }) => ({ bold: e.isActive('bold'), italic: e.isActive('italic'), bullets: e.isActive('bulletList'), numbers: e.isActive('orderedList'), link: e.isActive('link') }),
  })
  const go = () => editor.chain().focus()
  const tools: Tool[] = [
    { label: 'Bold', icon: Bold, on: at.bold, run: () => go().toggleBold().run() },
    { label: 'Italic', icon: Italic, on: at.italic, run: () => go().toggleItalic().run() },
    { label: 'Bulleted list', icon: List, on: at.bullets, run: () => go().toggleBulletList().run() },
    { label: 'Numbered list', icon: ListOrdered, on: at.numbers, run: () => go().toggleOrderedList().run() },
  ]
  return (
    <div className="flex items-center gap-0.5 border-b px-2 py-1" role="toolbar" aria-label="Writer’s brief formatting">
      {tools.map((t) => <ToolButton key={t.label} tool={t} />)}
      <EditLink editor={editor} on={at.link} />
    </div>
  )
}

/**
 * Instructions for the writer, beside the draft. Never scored and never exported: it is a
 * separate document, so nothing has to be stripped from the draft on the way out.
 */
export function WriterBrief({ editor, canEdit, saving, flow }: { editor: TEditor | null; canEdit: boolean; saving: string; flow?: boolean }) {
  const [open, setOpen] = useWriterBriefOpen()
  // Tracks the content so a view-only reader sees the card only when there is something in it.
  const blank = useEditorState({ editor, selector: ({ editor: e }) => (e ? isBlank(e.getJSON()) : true) })
  if (!editor || (!canEdit && blank)) return null
  return (
    <section aria-label="Writer’s brief" className={`card flex flex-none flex-col overflow-hidden ${open && !flow ? 'max-h-[45%]' : ''}`}>
      <div className="flex h-10 flex-none items-center gap-2 pr-3 pl-1.5">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex h-8 items-center gap-1.5 rounded-lg px-1.5 font-semibold hover:bg-accent">
          {open ? <ChevronDown className="size-4 text-muted-foreground" /> : <ChevronRight className="size-4 text-muted-foreground" />}
          Writer’s brief
        </button>
        <span className="ml-auto min-w-0 truncate text-[12px] text-muted-foreground" role="status">{canEdit ? saving : 'View only'} · not scored</span>
      </div>
      {open && (
        <>
          {canEdit && <Tools editor={editor} />}
          <div className={flow ? 'writer-brief px-4 py-3' : 'writer-brief min-h-0 flex-1 overflow-y-auto px-4 py-3'}><Draft editor={editor} /></div>
        </>
      )}
    </section>
  )
}
