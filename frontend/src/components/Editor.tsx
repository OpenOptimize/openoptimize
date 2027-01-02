import { EditorContent, useEditor, useEditorState, type Editor as TEditor, type JSONContent } from '@tiptap/react'
import { createNodeFromContent } from '@tiptap/core'
import type { Node as PMNode, Schema } from '@tiptap/pm/model'
import Placeholder from '@tiptap/extension-placeholder'
import { Bold, Code, Highlighter, ImagePlus, Italic, Link2, List, ListOrdered, Minus, MoreHorizontal, Quote, Redo2, RemoveFormatting, Strikethrough, Table, Underline, Undo2, type LucideIcon } from 'lucide-react'
import { useState, type FormEvent, useRef } from 'react'
import { IMAGE_TYPES, limitText, uploadImages, uploadsOf, type Uploads } from '@/lib/image'
import { imageAt, keptAddresses, type ImageAddresses } from '@/lib/image-address'
import { Button } from './ui/button'
import { Input } from './ui/input'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './ui/select'
import { draftExtensions } from '@/lib/draft-schema'
import { Find } from '@/lib/find'
import { TermMarks } from '@/lib/terms'
import { linkAddress } from '@/lib/link'
import { shortAddress } from '@/lib/sites'
import { LinkSpotMark, useFound, type FindPages } from '@/lib/links'
import { cleanPaste } from '@/lib/paste'
import { BriefPaste } from '@/lib/writer-brief'
import { cn } from '@/lib/utils'

const isEmpty = (doc: JSONContent) => !doc.content?.length || (doc.content.length === 1 && !doc.content[0]!.content?.length)

/** A new draft opens on an empty title, so the first thing typed is the H1. */
const starting = (doc: JSONContent): JSONContent => (isEmpty(doc) ? { type: 'doc', content: [{ type: 'heading', attrs: { level: 1 } }] } : doc)

export function useDraft(opts: { doc: JSONContent; editable: boolean; onChange: (doc: JSONContent) => void; onFind?: () => void; uploads?: Uploads | null; onBriefTable?: (on: boolean) => void; addresses?: ImageAddresses }) {
  // The editor is made once; the latest handler is read when the shortcut is pressed.
  const onFind = useRef(opts.onFind)
  onFind.current = opts.onFind
  const onBriefTable = useRef(opts.onBriefTable)
  onBriefTable.current = opts.onBriefTable
  const uploads = useRef(opts.uploads ?? null)
  uploads.current = opts.uploads ?? null
  const addresses = useRef(opts.addresses ?? keptAddresses)
  addresses.current = opts.addresses ?? keptAddresses
  return useEditor({
    extensions: [
      ...draftExtensions({ uploads: () => uploads.current, addresses: () => addresses.current }),
      Find.configure({ onOpen: () => onFind.current?.() }),
      TermMarks,
      LinkSpotMark,
      Placeholder.configure({ placeholder: ({ node }) => (node.type.name === 'heading' ? 'Title' : 'Start writing…') }),
      // A pasted brief table goes in like anything else. The person is then offered one click to move it out.
      BriefPaste.configure({ onPending: (on) => onBriefTable.current?.(on) }),
    ],
    content: starting(opts.doc),
    editable: opts.editable,
    onUpdate: ({ editor }) => opts.onChange(editor.getJSON()),
    editorProps: {
      attributes: { class: 'prose-draft', spellcheck: 'true', 'aria-label': 'Draft' },
      transformPastedHTML: cleanPaste,
    },
  })
}

/** The writer's brief: the same things a draft can hold, without term marks, find or uploads. */
export function useWriterBriefEditor(opts: { doc: JSONContent; editable: boolean; onChange: (doc: JSONContent) => void; addresses?: ImageAddresses }) {
  const addresses = useRef(opts.addresses ?? keptAddresses)
  addresses.current = opts.addresses ?? keptAddresses
  return useEditor({
    extensions: [
      ...draftExtensions({ addresses: () => addresses.current }),
      Placeholder.configure({ placeholder: 'Audience, angle, outline, links to include, tone, deadline…' }),
    ],
    content: opts.doc,
    editable: opts.editable,
    onUpdate: ({ editor }) => opts.onChange(editor.getJSON()),
    editorProps: { attributes: { class: 'prose-draft', spellcheck: 'true', 'aria-label': 'Instructions' }, transformPastedHTML: cleanPaste },
  })
}

/** The draft as the editor would hold it, without an editor. */
export const readDoc = (doc: JSONContent, schema: Schema): PMNode => createNodeFromContent(starting(doc), schema) as PMNode

/** A draft to read and copy from, never to type in. */
export function useReader(opts: { doc: JSONContent; addresses?: ImageAddresses; label: string }) {
  const addresses = useRef(opts.addresses ?? keptAddresses)
  addresses.current = opts.addresses ?? keptAddresses
  return useEditor({
    extensions: draftExtensions({ addresses: () => addresses.current }),
    content: starting(opts.doc),
    editable: false,
    // Reached with Tab, so a long version can be scrolled and copied from the keyboard.
    editorProps: { attributes: { class: 'prose-draft', role: 'document', 'aria-label': opts.label, tabindex: '0' } },
  })
}

export function Draft({ editor, className }: { editor: TEditor | null; className?: string }) {
  return <EditorContent editor={editor} className={cn('draft', className)} />
}

// Shown in each tool's tooltip. Apple keyboards have a Command key; the rest use Control.
const MOD = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl+'
const SHIFT = MOD === '⌘' ? '⇧' : 'Shift+'
const ALT = MOD === '⌘' ? '⌥' : 'Alt+'

export type Tool = { label: string; keys?: string; icon: LucideIcon; on?: boolean; off?: boolean; run: () => void }
const BLOCKS = [{ value: 'p', label: 'Paragraph' }, ...[1, 2, 3, 4, 5, 6].map((n) => ({ value: `h${n}`, label: `Heading ${n}` }))]

export function ToolButton({ tool }: { tool: Tool }) {
  const hint = tool.keys ? `${tool.label} (${tool.keys})` : tool.label
  // Keeping the mouse press from moving focus leaves the selection in the draft.
  return (
    <button type="button" aria-label={tool.label} title={hint} aria-pressed={tool.on} disabled={tool.off} onMouseDown={(e) => e.preventDefault()} onClick={tool.run} className="tool">
      <tool.icon className="size-4" />
    </button>
  )
}

export const Rule = () => <span className="mx-1 h-4 w-px flex-none bg-border" aria-hidden />

export function Toolbar({ editor, className, findPages }: { editor: TEditor | null; className?: string; /** Set where the draft has a site whose pages can be linked. */ findPages?: FindPages }) {
  // The toolbar follows the cursor: which block it is in, which marks are on, what can be undone.
  const at = useEditorState({
    editor,
    selector: ({ editor: e }) => e && {
      block: e.isActive('heading') ? `h${e.getAttributes('heading').level}` : 'p',
      bold: e.isActive('bold'), italic: e.isActive('italic'), highlight: e.isActive('highlight'), underline: e.isActive('underline'), strike: e.isActive('strike'), code: e.isActive('code'),
      bullets: e.isActive('bulletList'), numbers: e.isActive('orderedList'), quote: e.isActive('blockquote'), link: e.isActive('link'),
      undo: e.can().undo(), redo: e.can().redo(), table: e.isActive('table'),
    },
  })
  if (!editor || !editor.isEditable || !at) return null
  const go = () => editor.chain().focus()
  const setBlock = (value: string) => {
    if (value === 'p') go().setParagraph().run()
    else go().setHeading({ level: Number(value[1]) as 1 | 2 | 3 | 4 | 5 | 6 }).run()
  }
  const history: Tool[] = [
    { label: 'Undo', keys: `${MOD}Z`, icon: Undo2, off: !at.undo, run: () => go().undo().run() },
    { label: 'Redo', keys: `${MOD}${SHIFT}Z`, icon: Redo2, off: !at.redo, run: () => go().redo().run() },
  ]
  const marks: Tool[] = [
    { label: 'Bold', keys: `${MOD}B`, icon: Bold, on: at.bold, run: () => go().toggleBold().run() },
    { label: 'Italic', keys: `${MOD}I`, icon: Italic, on: at.italic, run: () => go().toggleItalic().run() },
    { label: 'Highlight', keys: `${MOD}${SHIFT}H`, icon: Highlighter, on: at.highlight, run: () => go().toggleHighlight().run() },
  ]
  const lists: Tool[] = [
    { label: 'Bulleted list', keys: `${MOD}${SHIFT}8`, icon: List, on: at.bullets, run: () => go().toggleBulletList().run() },
    { label: 'Numbered list', keys: `${MOD}${SHIFT}7`, icon: ListOrdered, on: at.numbers, run: () => go().toggleOrderedList().run() },
    { label: 'Quote', keys: `${MOD}${SHIFT}B`, icon: Quote, on: at.quote, run: () => go().toggleBlockquote().run() },
  ]
  const more: Tool[] = [
    { label: 'Underline', keys: `${MOD}U`, icon: Underline, on: at.underline, run: () => go().toggleUnderline().run() },
    { label: 'Strikethrough', keys: `${MOD}${SHIFT}S`, icon: Strikethrough, on: at.strike, run: () => go().toggleStrike().run() },
    { label: 'Inline code', keys: `${MOD}E`, icon: Code, on: at.code, run: () => go().toggleCode().run() },
    { label: 'Dividing line', icon: Minus, run: () => go().setHorizontalRule().run() },
    { label: 'Clear formatting', icon: RemoveFormatting, run: () => go().unsetAllMarks().clearNodes().run() },
  ]
  return (
    <div className={cn('flex items-center', className)} role="toolbar" aria-label="Formatting">
      {history.map((t) => <ToolButton key={t.label} tool={t} />)}
      <Rule />
      <Select value={at.block} onValueChange={(v) => v && setBlock(v)} items={BLOCKS}>
        <SelectTrigger aria-label="Text style" title={`Text style (${MOD}${ALT}1 to 6 for headings, ${MOD}${ALT}0 for a paragraph)`} className="h-[30px] w-[118px] gap-1.5 rounded-lg border-0 px-2 text-[13px] font-medium shadow-none hover:bg-accent"><SelectValue /></SelectTrigger>
        <SelectContent>{BLOCKS.map((b) => <SelectItem key={b.value} value={b.value}>{b.label}</SelectItem>)}</SelectContent>
      </Select>
      <Rule />
      {marks.map((t) => <ToolButton key={t.label} tool={t} />)}
      <EditLink editor={editor} on={at.link} find={findPages} />
      <Rule />
      {lists.map((t) => <ToolButton key={t.label} tool={t} />)}
      <AddImage editor={editor} />
      <TableTools editor={editor} inside={at.table} />
      <Popover>
        <PopoverTrigger render={<button type="button" aria-label="More formatting" title="More formatting" className="tool" />}><MoreHorizontal className="size-4" /></PopoverTrigger>
        <PopoverContent align="end" className="w-60 gap-0.5 p-1.5 text-[13.5px]">
          {more.map((t) => (
            <button key={t.label} type="button" className="nav-item" aria-pressed={t.on} onMouseDown={(e) => e.preventDefault()} onClick={t.run}>
              <t.icon className="size-4 flex-none" />
              <span className={t.on ? 'text-foreground' : ''}>{t.label}</span>
              {t.keys && <kbd className="ml-auto">{t.keys}</kbd>}
            </button>
          ))}
        </PopoverContent>
      </Popover>
    </div>
  )
}

/**
 * After a tool in a popover changes the draft, closing the popover puts the
 * cursor back in the draft so typing continues there. Closing it unused
 * returns to its toolbar button as usual.
 */
function useBackToDraft(editor: TEditor) {
  const acted = useRef(false)
  return {
    acted: () => { acted.current = true },
    finalFocus: () => {
      const was = acted.current
      acted.current = false
      return was ? editor.view.dom : true
    },
  }
}

/** Inserts a table, or changes the one the cursor is in. */
function TableTools({ editor, inside }: { editor: TEditor; inside: boolean }) {
  const [open, setOpen] = useState(false)
  const back = useBackToDraft(editor)
  const go = () => editor.chain().focus()
  const actions: [string, () => void][] = inside
    ? [
        ['Add row above', () => go().addRowBefore().run()],
        ['Add row below', () => go().addRowAfter().run()],
        ['Add column left', () => go().addColumnBefore().run()],
        ['Add column right', () => go().addColumnAfter().run()],
        ['Header row on or off', () => go().toggleHeaderRow().run()],
        ['Delete row', () => go().deleteRow().run()],
        ['Delete column', () => go().deleteColumn().run()],
        ['Delete table', () => go().deleteTable().run()],
      ]
    : [
        ['Insert table', () => {
          const { $from } = editor.state.selection
          if ($from.parent.type.name !== 'heading') return void go().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
          // From a heading the table goes below it, and the cursor into its first cell
          // (four steps in: table, row, cell, paragraph).
          const row = (type: string) => ({ type: 'tableRow', content: Array.from({ length: 3 }, () => ({ type, content: [{ type: 'paragraph' }] })) })
          const at = $from.after()
          go().insertContentAt(at, { type: 'table', content: [row('tableHeader'), row('tableCell'), row('tableCell')] }).setTextSelection(at + 4).run()
        }],
      ]
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" aria-label="Table" title={inside ? 'Change this table' : 'Table'} aria-pressed={inside} className="tool" />}><Table className="size-4" /></PopoverTrigger>
      <PopoverContent align="start" finalFocus={back.finalFocus} className="w-52 gap-0.5 p-1.5 text-[13.5px]">
        {actions.map(([label, run]) => (
          <button key={label} type="button" className="nav-item" onMouseDown={(e) => e.preventDefault()} onClick={() => { back.acted(); run(); if (!inside || label === 'Delete table') setOpen(false) }}>{label}</button>
        ))}
        {inside && <p className="px-2.5 pb-1 pt-1.5 text-[12px] text-muted-foreground">Tab moves to the next cell and adds a row at the end.</p>}
      </PopoverContent>
    </Popover>
  )
}

/** Adds, changes or removes the link on the selected text. With nothing selected, the address itself becomes the link's text. */
export function EditLink({ editor, on, find }: { editor: TEditor; on: boolean; find?: FindPages }) {
  const back = useBackToDraft(editor)
  const [open, setOpen] = useState(false)
  const [href, setHref] = useState('')
  const address = linkAddress(href)
  // A whole address is not looked for. Nor is the one the link has, until it is changed.
  const [was, setWas] = useState('')
  const looking = open && href !== was && !/^([a-z][a-z0-9+.-]*:|#)/i.test(href.trim()) ? href : ''
  const { found, failed } = useFound(find, looking)
  const show = (next: boolean) => {
    const now = (editor.getAttributes('link').href as string | undefined) ?? ''
    if (next) { setHref(now); setWas(now) }
    setOpen(next)
  }
  const apply = (e: FormEvent) => {
    e.preventDefault()
    if (address) put(address, href.trim())
  }
  const put = (to: string, text: string) => {
    back.acted()
    const chain = editor.chain().focus().extendMarkRange('link')
    if (editor.state.selection.empty && !on) chain.insertContent({ type: 'text', text, marks: [{ type: 'link', attrs: { href: to } }] }).run()
    else chain.setLink({ href: to }).run()
    setOpen(false)
  }
  const remove = () => {
    back.acted()
    editor.chain().focus().extendMarkRange('link').unsetLink().run()
    setOpen(false)
  }
  return (
    <Popover open={open} onOpenChange={show}>
      <PopoverTrigger render={<button type="button" aria-label="Link" title="Link" aria-pressed={on} className="tool" />}><Link2 className="size-4" /></PopoverTrigger>
      <PopoverContent data-closes-first align="start" finalFocus={back.finalFocus} className="w-80 p-3 text-[13.5px]">
        <form onSubmit={apply} className="grid gap-2.5">
          <label className="grid gap-1">
            <span>{find ? 'Page or address' : 'Link address'}</span>
            <Input value={href} onChange={(e) => setHref(e.target.value)} placeholder={find ? 'Find a page, or https://' : 'https://'} autoFocus aria-invalid={!find && href.trim() !== '' && !address} />
          </label>
          {found && found.pages.length > 0 && (
            <ul className="box max-h-56 divide-y overflow-y-auto" aria-label="Pages found">
              {found.pages.map((p) => (
                <li key={p.address}>
                  <button type="button" className="block w-full px-3 py-2 text-left hover:bg-accent" onClick={() => put(p.address, p.title || p.address)}>
                    <span className="block break-words font-medium">{p.title || p.address}</span>
                    <span className="block truncate text-[12.5px] text-muted-foreground">{shortAddress(p.address, p.address)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="text-[12.5px] text-muted-foreground empty:hidden" role="status">
            {failed ? 'Pages could not be looked up. Try again.' : found && !found.pages.length && !address ? 'No page matches. Enter a full address to link anywhere.' : found?.more ? 'There are more. Type more words to narrow them.' : ''}
          </p>
          <div className="flex items-center gap-2">
            <Button type="submit" size="sm" className="pointer-coarse:h-10 max-sm:h-10" disabled={!address}>{on ? 'Update link' : 'Add link'}</Button>
            {on && <Button type="button" size="sm" variant="outline" className="pointer-coarse:h-10 max-sm:h-10" onClick={remove}>Remove link</Button>}
            {on && address && /^https?:/i.test(address) && <a className="ml-auto text-muted-foreground underline hover:text-foreground" href={address} target="_blank" rel="noreferrer noopener">Open</a>}
          </div>
        </form>
      </PopoverContent>
    </Popover>
  )
}

const webAddress = (text: string) => /^https?:\/\/\S+$/i.test(text)

/** Adds an image by upload or by its address. The score counts images; it does not read them. */
function AddImage({ editor }: { editor: TEditor }) {
  const back = useBackToDraft(editor)
  const [open, setOpen] = useState(false)
  const [src, setSrc] = useState('')
  const [alt, setAlt] = useState('')
  const picker = useRef<HTMLInputElement>(null)
  const uploads = uploadsOf(editor)
  const upload = (files: FileList | null) => {
    if (!files?.length) return
    back.acted()
    uploadImages(editor, [...files])
    setOpen(false)
  }
  const add = (e: FormEvent) => {
    e.preventDefault()
    const address = src.trim()
    if (!webAddress(address)) return
    const image = imageAt(address, alt)
    const { $from } = editor.state.selection
    // From a heading the image goes below it: an empty title would otherwise be replaced.
    back.acted()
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
      <PopoverContent align="start" finalFocus={back.finalFocus} className="w-80 p-3 text-[13.5px]">
        {uploads && (
          <div className="mb-3 grid gap-1.5 border-b pb-3">
            <input ref={picker} type="file" accept={IMAGE_TYPES.join(',')} multiple hidden onChange={(e) => { upload(e.target.files); e.target.value = '' }} />
            <Button type="button" size="sm" onClick={() => picker.current?.click()}>Upload images</Button>
            <p className="text-[12.5px] text-muted-foreground">{limitText(uploads.maxBytes)} You can also paste an image or drop it on the draft.</p>
          </div>
        )}
        <form onSubmit={add} className="grid gap-2.5">
          <label className="grid gap-1">
            <span>{uploads ? 'Or an image address' : 'Image address'}</span>
            <Input type="url" value={src} onChange={(e) => setSrc(e.target.value)} placeholder="https://" autoFocus={!uploads} />
          </label>
          <label className="grid gap-1">
            <span>Description</span>
            <Input value={alt} onChange={(e) => setAlt(e.target.value)} placeholder="What the image shows" />
          </label>
          <Button type="submit" size="sm" variant={uploads ? 'outline' : 'default'} disabled={!webAddress(src.trim())}>Add image</Button>
        </form>
      </PopoverContent>
    </Popover>
  )
}
