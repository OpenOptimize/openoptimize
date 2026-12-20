// The draft's image: where it comes from (an address or an upload), what it
// carries (description, caption, size, alignment) and how it is written out.
import Image, { type ImageOptions } from '@tiptap/extension-image'
import { mergeAttributes, type Editor } from '@tiptap/core'
import { ReactNodeViewRenderer } from '@tiptap/react'
import { Plugin, PluginKey, type Transaction } from '@tiptap/pm/state'
import { Decoration, DecorationSet, type EditorView } from '@tiptap/pm/view'
import { DOMSerializer, type Node as PMNode, type Schema } from '@tiptap/pm/model'
import { Abandoned, sendWhenHere } from './held-upload'
import { keptAddress } from './image-address'
import { ImageView } from '@/components/ImageView'

/** How an editor sends a file to be kept, and what the install will take. Absent where nothing can be uploaded. */
export type Uploads = { send: (file: File) => Promise<string>; maxBytes: number; onError: (message: string) => void }
export type Align = 'left' | 'center' | 'right'
export type ImageAttrs = { src: string | null; alt: string | null; title: string | null; caption: string | null; width: number | null; align: Align | null }
type Options = ImageOptions & { uploads: () => Uploads | null; shown: () => (src: string) => string; outside: () => (src: string) => string }

export const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp']
const megabytes = (bytes: number) => `${Number((bytes / 1_000_000).toFixed(1))} MB`
export const limitText = (maxBytes: number) => `PNG, JPEG, GIF or WebP, up to ${megabytes(maxBytes)} each.`
/** Narrowest an image goes, as a share of the text width. */
export const MIN_WIDTH = 10

const imgOf = (el: HTMLElement) => (el.tagName === 'IMG' ? el : el.querySelector('img'))
const ALIGNS: Align[] = ['left', 'center', 'right']

/** The size and place of an image as plain styles, so an export keeps them wherever it is pasted. */
function place(attrs: ImageAttrs, block: boolean): Record<string, string> {
  const styles: string[] = []
  if (attrs.width) styles.push(`width: ${attrs.width}%`)
  if (attrs.align === 'center' || attrs.align === 'right') {
    if (block) styles.push('display: block')
    styles.push(attrs.align === 'center' ? 'margin-left: auto; margin-right: auto' : 'margin-left: auto')
  }
  return {
    ...(attrs.width ? { 'data-width': String(attrs.width) } : {}),
    ...(attrs.align ? { 'data-align': attrs.align } : {}),
    ...(styles.length ? { style: styles.join('; ') } : {}),
  }
}

const uploading = new PluginKey<DecorationSet>('imageUploads')

// Aborted when its editor closes, so an upload waiting for its workspace is never sent after.
const closing = new WeakMap<EditorView, AbortController>()
function leaving(view: EditorView): AbortSignal {
  let controller = closing.get(view)
  if (!controller) {
    controller = new AbortController()
    closing.set(view, controller)
  }
  return controller.signal
}
type Change = { add?: { id: object; pos: number }; remove?: { id: object } }

/** Whether any image is still on its way into this draft. */
export const uploadsPending = (editor: Editor): boolean => (uploading.getState(editor.state)?.find().length ?? 0) > 0

/** An upload arriving: its image going in where its placeholder was. */
export const isUploadArriving = (tr: Transaction) => tr.getMeta(uploading) !== undefined

const imagesIn = (data: DataTransfer | null) => [...(data?.files ?? [])].filter((f) => f.type.startsWith('image/'))

/** Where a new image goes: after the block the position is in, so nothing being written is split. */
function below(view: EditorView, pos: number): number {
  const $pos = view.state.doc.resolve(Math.min(pos, view.state.doc.content.size))
  return $pos.depth ? $pos.after($pos.depth) : $pos.pos
}

/**
 * Send each file and put its image in the draft when it has arrived. Until
 * then a placeholder holds the spot and moves with the text around it, so
 * nothing unfinished is ever saved in the draft.
 */
function send(view: EditorView, uploads: Uploads, files: File[], pos: number): void {
  for (const file of files) {
    if (!IMAGE_TYPES.includes(file.type)) {
      uploads.onError(`"${file.name}" is not an image this draft can hold. Use ${limitText(uploads.maxBytes)}`)
      continue
    }
    if (file.size > uploads.maxBytes) {
      uploads.onError(`"${file.name}" is too big. Use ${limitText(uploads.maxBytes)}`)
      continue
    }
    const id = {}
    view.dispatch(view.state.tr.setMeta(uploading, { add: { id, pos: below(view, pos) } } satisfies Change).setMeta('addToHistory', false))
    const settle = (src: string | null) => {
      if (view.isDestroyed) return
      const [held] = uploading.getState(view.state)?.find(undefined, undefined, (spec: { id?: object }) => spec.id === id) ?? []
      const tr = view.state.tr.setMeta(uploading, { remove: { id } } satisfies Change)
      if (src && held) tr.insert(held.from, view.state.schema.nodes.image!.create({ src }))
      else tr.setMeta('addToHistory', false)
      view.dispatch(tr)
    }
    const held = () => uploading.getState(view.state)?.find(undefined, undefined, (spec: { id?: object }) => spec.id === id).length
    // Refused by a stale tab, the placeholder and the file wait until this tab works in its
    // workspace again; an editor closed, or a placeholder gone, meanwhile sends nothing.
    sendWhenHere(uploads.send, file, () => view.isDestroyed || !held(), leaving(view)).then(settle, (e: unknown) => {
      settle(null)
      if (!(e instanceof Abandoned)) uploads.onError(e instanceof Error ? e.message : 'That image could not be uploaded. Try again.')
    })
  }
}

/**
 * What a copy puts on the clipboard: the draft as it is, but each upload at its address
 * outside the app. The draft itself, and a drag inside it, keep the upload's own address.
 */
function copyingOutside(schema: Schema, outside: () => (src: string) => string): DOMSerializer {
  const base = DOMSerializer.fromSchema(schema)
  const image = base.nodes.image!
  return new DOMSerializer(
    {
      ...base.nodes,
      image: (node: PMNode) => {
        const src = node.attrs.src as string | null
        return image(src ? node.type.create({ ...node.attrs, src: outside()(src) }) : node)
      },
    },
    base.marks,
  )
}

const optionsOf = (editor: Editor) => editor.extensionManager.extensions.find((e) => e.name === 'image')?.options as Options | undefined

/** What this editor can upload, or null where it cannot (a view-only link, a test). */
export const uploadsOf = (editor: Editor): Uploads | null => optionsOf(editor)?.uploads() ?? null

/** Upload files chosen with a picker and add them at the cursor. */
export function uploadImages(editor: Editor, files: File[]): void {
  const uploads = uploadsOf(editor)
  if (uploads) send(editor.view, uploads, files, editor.state.selection.to)
}

export const DraftImage = Image.extend<Options>({
  addOptions() {
    return { ...this.parent!(), uploads: () => null, shown: () => (src: string) => src, outside: () => (src: string) => src }
  },

  addAttributes() {
    const none = () => ({})
    return {
      // A copy from this install goes back to the upload's own address, so no key or link is saved in a draft.
      src: { default: null, parseHTML: (el: HTMLElement) => { const src = imgOf(el)?.getAttribute('src'); return src ? keptAddress(src) : null } },
      alt: { default: null, parseHTML: (el: HTMLElement) => imgOf(el)?.getAttribute('alt') || null },
      title: { default: null, parseHTML: (el: HTMLElement) => imgOf(el)?.getAttribute('title') || null },
      // A caption is carried with the image, not read as the draft's words: one on a ranking page is not read either.
      caption: { default: null, renderHTML: none, parseHTML: (el: HTMLElement) => (el.tagName === 'FIGURE' ? el.querySelector('figcaption')?.textContent?.replace(/\s+/g, ' ').trim() || null : null) },
      // A share of the text width, so it holds on any screen and in any export.
      width: {
        default: null,
        renderHTML: none,
        parseHTML: (el: HTMLElement) => {
          const n = Math.round(Number(el.getAttribute('data-width') ?? imgOf(el)?.getAttribute('data-width')))
          return n >= MIN_WIDTH && n <= 100 ? n : null
        },
      },
      align: {
        default: null,
        renderHTML: none,
        parseHTML: (el: HTMLElement) => {
          const a = (el.getAttribute('data-align') ?? imgOf(el)?.getAttribute('data-align')) as Align | null
          return a && ALIGNS.includes(a) ? a : null
        },
      },
    }
  },

  parseHTML() {
    return [
      // A figure is read as its picture and caption. One holding something else (a table, a video) is left to the other rules.
      { tag: 'figure', getAttrs: (el: HTMLElement) => (el.querySelector('img[src]:not([src^="data:"])') ? null : false) },
      { tag: 'img[src]:not([src^="data:"])' },
    ]
  },

  renderHTML({ node, HTMLAttributes }) {
    const attrs = node.attrs as ImageAttrs
    if (!attrs.caption) return ['img', mergeAttributes(this.options.HTMLAttributes, HTMLAttributes, place(attrs, true))]
    const img = mergeAttributes(this.options.HTMLAttributes, HTMLAttributes, attrs.width ? { style: 'width: 100%' } : {})
    return ['figure', place(attrs, false), ['img', img], ['figcaption', {}, attrs.caption]]
  },

  addNodeView() {
    return ReactNodeViewRenderer(ImageView)
  },

  addProseMirrorPlugins() {
    const uploads = () => this.options.uploads()
    const outside = () => this.options.outside()
    const copier = copyingOutside(this.editor.schema, outside)
    return [
      new Plugin<DecorationSet>({
        key: uploading,
        state: {
          init: () => DecorationSet.empty,
          apply(tr, set) {
            let next = set.map(tr.mapping, tr.doc)
            const change = tr.getMeta(uploading) as Change | undefined
            if (change?.add) {
              const el = document.createElement('div')
              el.className = 'image-uploading'
              el.textContent = 'Uploading image…'
              next = next.add(tr.doc, [Decoration.widget(change.add.pos, el, { id: change.add.id })])
            }
            const gone = change?.remove
            if (gone) next = next.remove(next.find(undefined, undefined, (spec: { id?: object }) => spec.id === gone.id))
            return next
          },
        },
        view: (view) => ({ destroy: () => closing.get(view)?.abort() }),
        props: {
          decorations: (state) => uploading.getState(state),
          // A copy made with the keyboard carries what Copy draft carries, so it loads wherever it is pasted.
          clipboardSerializer: copier,
          handlePaste(view, event) {
            const files = imagesIn(event.clipboardData)
            const can = uploads()
            // A copy from a word processor carries a picture of itself beside the text: the text is what was meant.
            if (!can || !files.length || event.clipboardData?.getData('text/html')) return false
            send(view, can, files, view.state.selection.to)
            return true
          },
          handleDrop(view, event, _slice, moved) {
            const files = imagesIn(event.dataTransfer)
            const can = uploads()
            if (moved || !can || !files.length) return false
            event.preventDefault()
            send(view, can, files, view.posAtCoords({ left: event.clientX, top: event.clientY })?.pos ?? view.state.selection.to)
            return true
          },
        },
      }),
    ]
  },
})
