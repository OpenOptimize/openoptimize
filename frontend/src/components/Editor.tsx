import { EditorContent, useEditor, type Editor as TEditor, type JSONContent } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import Placeholder from '@tiptap/extension-placeholder'
import { Bold, Heading2, Italic, List, Quote } from 'lucide-react'
import { cn } from '@/lib/utils'

const isEmpty = (doc: JSONContent) => !doc.content?.length || (doc.content.length === 1 && !doc.content[0]!.content?.length)

/** A new draft opens on an empty title, so the first thing typed is the H1. */
const starting = (doc: JSONContent): JSONContent => (isEmpty(doc) ? { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 } }] } : doc)

export function useDraft(opts: { doc: JSONContent; editable: boolean; onChange: (doc: JSONContent) => void }) {
  return useEditor({
    extensions: [
      StarterKit.configure({ heading: { levels: [1, 2, 3] } }),
      Placeholder.configure({ placeholder: ({ node }) => (node.type.name === 'heading' ? 'Title' : 'Start writing…') }),
    ],
    content: starting(opts.doc),
    editable: opts.editable,
    onUpdate: ({ editor }) => opts.onChange(editor.getJSON()),
    editorProps: { attributes: { class: 'prose-draft', spellcheck: 'true', 'aria-label': 'Draft' } },
  })
}

export function Draft({ editor, className }: { editor: TEditor | null; className?: string }) {
  return <EditorContent editor={editor} className={cn('draft', className)} />
}

export function Toolbar({ editor, className }: { editor: TEditor | null; className?: string }) {
  if (!editor || !editor.isEditable) return null
  const tools = [
    { label: 'Subheading', icon: Heading2, on: editor.isActive('heading', { level: 2 }), run: () => editor.chain().focus().toggleHeading({ level: 2 }).run() },
    { label: 'Bold', icon: Bold, on: editor.isActive('bold'), run: () => editor.chain().focus().toggleBold().run() },
    { label: 'Italic', icon: Italic, on: editor.isActive('italic'), run: () => editor.chain().focus().toggleItalic().run() },
    { label: 'List', icon: List, on: editor.isActive('bulletList'), run: () => editor.chain().focus().toggleBulletList().run() },
    { label: 'Quote', icon: Quote, on: editor.isActive('blockquote'), run: () => editor.chain().focus().toggleBlockquote().run() },
  ]
  return (
    <div className={cn('flex items-center', className)} role="toolbar" aria-label="Formatting">
      {tools.map((t) => (
        <button key={t.label} type="button" aria-label={t.label} title={t.label} aria-pressed={t.on} onMouseDown={(e) => e.preventDefault()} onClick={t.run} className="tool">
          <t.icon className="size-4" />
        </button>
      ))}
    </div>
  )
}
