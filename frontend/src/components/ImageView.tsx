import { NodeViewWrapper, type NodeViewProps } from '@tiptap/react'
import { AlignCenter, AlignLeft, AlignRight } from 'lucide-react'
import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { Input } from './ui/input'
import { ApiError } from '@/lib/api'
import { holdInPlace } from '@/lib/hold'
import { IMAGE_TYPES, MIN_WIDTH, limitText, type Align, type ImageAttrs, type Uploads } from '@/lib/image'

const SIZES: [string, number][] = [['Small', 33], ['Medium', 50], ['Large', 75], ['Full', 100]]
const ALIGNS = [['left', 'Align left', AlignLeft], ['center', 'Centre', AlignCenter], ['right', 'Align right', AlignRight]] as const

/** A text field that keeps its own value while typing, so the cursor stays put as each change reaches the draft. */
function Field({ label, value, placeholder, onChange }: { label: string; value: string; placeholder: string; onChange: (value: string) => void }) {
  const [text, setText] = useState(value)
  // An undo or a change made elsewhere arrives through the draft.
  useEffect(() => setText(value), [value])
  return (
    <label className="grid gap-1">
      <span>{label}</span>
      <Input value={text} placeholder={placeholder} onChange={(e) => { setText(e.target.value); onChange(e.target.value) }} />
    </label>
  )
}

/** An image in the draft. Selected, it shows what can be changed about it: description, caption, size, place, the file itself. */
export function ImageView({ node, selected, editor, updateAttributes, deleteNode, extension }: NodeViewProps) {
  const attrs = node.attrs as ImageAttrs
  const options = extension.options as { uploads: () => Uploads | null; shown: () => (src: string) => string }
  const uploads = options.uploads()
  const editing = editor.isEditable && selected
  const figure = useRef<HTMLElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const [dragged, setDragged] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const width = dragged ?? attrs.width
  const shown = attrs.src ? options.shown()(attrs.src) : ''
  // What could not be loaded, kept here and never in the draft: the address may answer another day.
  const [failed, setFailed] = useState<string | null>(null)
  const broken = !shown || failed === shown

  // Drag the corner to size the image against the text width. The side that is held in place depends on the alignment.
  const resize = (down: PointerEvent<HTMLButtonElement>) => {
    const el = figure.current
    const room = el?.parentElement?.clientWidth
    if (!el || !room) return
    down.preventDefault()
    const grip = down.currentTarget
    grip.setPointerCapture(down.pointerId)
    // The picture, not the figure: a small one's figure is wider, to hold its label.
    const from = el.querySelector('img')!.getBoundingClientRect().width
    const pull = attrs.align === 'center' ? 2 : attrs.align === 'right' ? -1 : 1
    let latest = attrs.width
    const move = (e: globalThis.PointerEvent) => {
      latest = Math.max(MIN_WIDTH, Math.min(100, Math.round(((from + (e.clientX - down.clientX) * pull) / room) * 100)))
      setDragged(latest)
    }
    const done = () => {
      grip.removeEventListener('pointermove', move)
      grip.removeEventListener('pointerup', done)
      grip.removeEventListener('pointercancel', done)
      setDragged(null)
      if (latest !== attrs.width) updateAttributes({ width: latest })
    }
    grip.addEventListener('pointermove', move)
    grip.addEventListener('pointerup', done)
    grip.addEventListener('pointercancel', done)
  }

  const replace = async (file: File | undefined) => {
    if (!file || !uploads) return
    if (!IMAGE_TYPES.includes(file.type) || file.size > uploads.maxBytes) return uploads.onError(`"${file.name}" cannot be used. Use ${limitText(uploads.maxBytes)}`)
    setBusy(true)
    try {
      updateAttributes({ src: await uploads.send(file) })
    } catch (e) {
      // Refused because another tab moved the session: the notice that stops this tab says so.
      if (!(e instanceof ApiError && e.status === 412)) uploads.onError(e instanceof Error ? e.message : 'That image could not be uploaded. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <NodeViewWrapper className="image-block" data-align={attrs.align ?? undefined} data-selected={selected || undefined}>
      <figure ref={figure} onPointerDownCapture={(e) => { if (!selected && editor.isEditable && e.button === 0 && !e.ctrlKey) holdInPlace(e.currentTarget) }} style={{ width: width ? `${width}%` : undefined }} data-broken={broken || undefined} data-sized={width ? '' : undefined}>
        <img src={shown} alt={attrs.alt ?? ''} title={attrs.title ?? undefined} draggable={false} hidden={broken} onError={() => setFailed(shown)} onLoad={() => setFailed(null)} />
        {broken && <div className="image-broken"><span>This image could not be loaded</span>{attrs.alt && <span className="sr-only">: {attrs.alt}</span>}</div>}
        {attrs.caption && <figcaption>{attrs.caption}</figcaption>}
        {editor.isEditable && !attrs.alt?.trim() && <span className="image-flag" title="No description">No description</span>}
        {editing && !broken && <button type="button" tabIndex={-1} aria-label="Drag to resize" title="Drag to resize" className="image-grip" onPointerDown={resize} />}
        {dragged !== null && <span className="image-size">{dragged}%</span>}
      </figure>
      {editing && (
        <div className="image-panel" contentEditable={false}>
          <Field label="Description" value={attrs.alt ?? ''} placeholder="What the image shows" onChange={(alt) => updateAttributes({ alt: alt || null })} />
          {!attrs.alt?.trim() && <p className="text-(--low-fg)">Screen readers and search engines read the description. Add one unless the image is only decoration.</p>}
          <Field label="Caption" value={attrs.caption ?? ''} placeholder="Shown under the image" onChange={(caption) => updateAttributes({ caption: caption || null })} />
          <div className="flex flex-wrap items-center gap-2">
            <span className="seg" role="group" aria-label="Size">
              {SIZES.map(([label, size]) => <button key={label} type="button" aria-pressed={attrs.width === size} onClick={() => updateAttributes({ width: attrs.width === size ? null : size })}>{label}</button>)}
            </span>
            <span className="seg" role="group" aria-label="Alignment">
              {ALIGNS.map(([value, label, Icon]) => <button key={value} type="button" aria-label={label} title={label} aria-pressed={(attrs.align ?? 'left') === value} onClick={() => updateAttributes({ align: value === 'left' ? null : (value satisfies Align) })}><Icon className="size-4" /></button>)}
            </span>
            {uploads && (
              <>
                <input ref={picker} type="file" accept={IMAGE_TYPES.join(',')} hidden onChange={(e) => { void replace(e.target.files?.[0]); e.target.value = '' }} />
                <button type="button" className="btn" disabled={busy} title={limitText(uploads.maxBytes)} onClick={() => picker.current?.click()}>{busy ? 'Uploading…' : 'Replace'}</button>
              </>
            )}
            <button type="button" className="btn" onClick={deleteNode}>Remove</button>
          </div>
        </div>
      )}
    </NodeViewWrapper>
  )
}
