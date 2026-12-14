import { EditorContent, useEditor, type Editor as TEditor, type JSONContent } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import Image from '@tiptap/extension-image'
import Placeholder from '@tiptap/extension-placeholder'
import { Bold, Heading2, ImagePlus, Italic, List, Quote } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Button } from './ui/button'
import { Input } from './ui/input'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { cn } from '@/lib/utils'

const isEmpty = (doc: JSONContent) => !doc.content?.length || (doc.content.length === 1 && !doc.content[0]!.content?.length)

/** A new draft opens on an empty title, so the first thing typed is the H1. */
const starting = (doc: JSONContent): JSONContent => (isEmpty(doc) ? { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 } }] } : doc)

export function useDraft(opts: { doc: JSONContent; editable: boolean; onChange: (doc: JSONContent) => void }) {
  return useEditor({
    extensions: [
      StarterKit.configure({ heading: { levels: [1, 2, 3] } }),
      // By address only: a pasted article keeps its images, and nothing is uploaded or stored here.
      Image,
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
      <AddImage editor={editor} />
    </div>
  )
}

const webAddress = (text: string) => /^https?:\/\/\S+$/i.test(text)

/** Adds an image by its address. The score counts images; it does not read them. */
function AddImage({ editor }: { editor: TEditor }) {
  const [open, setOpen] = useState(false)
  const [src, setSrc] = useState('')
  const [alt, setAlt] = useState('')
  const add = (e: FormEvent) => {
    e.preventDefault()
    const address = src.trim()
    if (!webAddress(address)) return
    const image = { type: 'image', attrs: { src: address, alt: alt.trim() } }
    const { $from } = editor.state.selection
    // From a heading the image goes below it: an empty title would otherwise be replaced.
    if ($from.parent.type.name === 'heading') editor.chain().focus().insertContentAt($from.after(), image).run()
    else editor.chain().focus().insertContent(image).run()
    setSrc('')
    setAlt('')
    setOpen(false)
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" aria-label="Image" title="Image" className="tool" />}>
        <ImagePlus className="size-4" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 p-3 text-[13.5px]">
        <form onSubmit={add} className="grid gap-2.5">
          <label className="grid gap-1">
            <span>Image address</span>
            <Input type="url" value={src} onChange={(e) => setSrc(e.target.value)} placeholder="https://" autoFocus />
          </label>
          <label className="grid gap-1">
            <span>Description</span>
            <Input value={alt} onChange={(e) => setAlt(e.target.value)} placeholder="What the image shows" />
          </label>
          <Button type="submit" size="sm" disabled={!webAddress(src.trim())}>Add image</Button>
        </form>
      </PopoverContent>
    </Popover>
  )
}
