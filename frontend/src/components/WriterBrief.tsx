import { useEditorState, type Editor as TEditor } from '@tiptap/react'
import { Bold, Italic, List, ListOrdered } from 'lucide-react'
import { Draft, EditLink, ToolButton, type Tool } from './Editor'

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
    <div className="flex items-center gap-0.5 border-b px-3 py-1" role="toolbar" aria-label="Instructions formatting">
      {tools.map((t) => <ToolButton key={t.label} tool={t} />)}
      <EditLink editor={editor} on={at.link} />
    </div>
  )
}

/** The writer's brief as the panel needs it. `revision` is the copy on screen, `readAs` the name this browser remembers it under. */
export type WriterBriefPanel = {
  editor: TEditor | null
  canEdit: boolean
  saving: string
  /** Changed somewhere else, so this copy takes no more changes. */
  frozen: boolean
  revision: number
  readAs: string
  /** Set to open it without a click: the first time in this browser, or when a pasted table has just moved into it. */
  asked: boolean
  answered: () => void
}

/**
 * Instructions for the writer, a view in the brief panel. Never scored and never part of a draft
 * export: it is a separate document, so nothing has to be stripped from the draft on the way out.
 * Only the brief's own export carries it (decision 0103).
 */
export function WriterBriefView({ editor, canEdit }: { editor: TEditor; canEdit: boolean }) {
  return (
    <section aria-label="Instructions" className="flex min-h-0 flex-1 flex-col">
      {canEdit && <Tools editor={editor} />}
      <div className="writer-brief min-h-0 flex-1 overflow-y-auto px-5 py-4"><Draft editor={editor} /></div>
    </section>
  )
}
