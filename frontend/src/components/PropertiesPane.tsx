import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { JSONContent } from '@tiptap/react'
import { ImagePlus } from 'lucide-react'
import { SiteMark } from './SiteIcon'
import { guides, type Brief, type PageMeta } from '@openoptimize/scorer'
import { ApiError } from '@/lib/api'
import { cutTo } from '@/lib/cut'
import { uploadIdOf, type ImageAddresses } from '@/lib/image-address'
import { IMAGE_TYPES, limitText } from '@/lib/image'
import { ALT_MAX, EXCERPT_MAX, choices, featuredOf, type FeaturedMode, type Properties } from '@/lib/properties'
import { savedSlug } from '@/lib/slug'

const label = 'text-[12.5px] font-semibold text-muted-foreground'
const field = 'w-full rounded-lg bg-transparent px-2.5 py-1.5 text-[14.5px] shadow-[inset_0_0_0_1px_var(--border)] outline-none placeholder:text-muted-foreground focus-visible:shadow-[inset_0_0_0_1.5px_var(--ring)] disabled:opacity-70'

/** The page's entry as Google shows it on a phone, which is about as wide as this panel. */
function Preview({ brief, meta, slug, keyword, host, siteName, onJump }: { brief: Pick<Brief, 'checks'>; meta: PageMeta; slug: string; keyword: string; host?: string; siteName?: string; onJump: () => void }) {
  const path = savedSlug(slug)
  // Cut at the most each may run to, so the preview shows what the counts above the draft warn of.
  const most = guides(brief)
  const title = cutTo(meta.title, most.title.max)
  const description = cutTo(meta.description, most.description.max)
  return (
    <section aria-labelledby="preview-heading" className="grid gap-1.5">
      <h3 id="preview-heading" className={label}>In search results</h3>
      <button type="button" onClick={onJump} aria-label="In search results. Go to the SEO fields above the draft." className="grid min-w-0 gap-2 rounded-lg px-3 py-3 text-left shadow-[inset_0_0_0_1px_var(--border)] hover:bg-accent">
        <span className="flex min-w-0 items-center gap-2.5">
          <SiteMark site={{ name: siteName || host || 'Your site', home: host ? `https://${host}` : '' }} size={28} round />
          <span className="grid min-w-0 leading-tight">
            <span className="truncate text-[14px]">{siteName || host || 'Your site'}</span>
            {(host || path) && <span className="truncate text-[12px] text-muted-foreground">{host && `https://${host}`}{path && ` › ${path}`}</span>}
          </span>
        </span>
        {/* Only the keyword standing in is held to two lines: a title is already cut, and a second cut would contradict the count. */}
        <span className={`break-words text-[18px] leading-[1.3] ${title ? 'text-(--result-link)' : 'line-clamp-2 text-muted-foreground'}`}>{title || keyword || 'No SEO title yet'}</span>
        <span className="break-words text-[14px] leading-[1.45] text-muted-foreground">{description || 'No meta description yet'}</span>
      </button>
    </section>
  )
}

const MODES: { mode: FeaturedMode; text: string }[] = [
  { mode: 'first', text: 'First image in the draft (automatic)' },
  { mode: 'none', text: 'None' },
  { mode: 'chosen', text: 'Choose an image' },
]

/** A text field that keeps its own value while typing, so the cursor stays put as each change reaches the draft. */
function Text({ id, value, onChange, ...rest }: { id: string; value: string; onChange: (value: string) => void; placeholder?: string; disabled?: boolean; maxLength?: number; 'aria-describedby'?: string }) {
  const [text, setText] = useState(value)
  const input = useRef<HTMLInputElement>(null)
  // A change made elsewhere arrives through the draft. While this field has the cursor it is the only source of change, and
  // emptying it must not snap back to the image's own description until it is left.
  useEffect(() => { if (document.activeElement !== input.current) setText(value) }, [value])
  return <input ref={input} id={id} className={field} value={text} onChange={(e) => { setText(e.target.value); onChange(e.target.value) }} onBlur={() => setText(value)} {...rest} />
}

function Featured({ value, doc, addresses, editable, onChange, upload }: { value: Properties; doc: JSONContent; addresses: ImageAddresses; editable: boolean; onChange: (next: Properties) => void; upload?: { send: (file: File) => Promise<string>; maxBytes: number } }) {
  const ids = useId()
  const picker = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const featured = featuredOf(value, doc, addresses)
  const options = choices(doc, addresses.owns)
  // "Choose an image" with nothing to choose yet waits for an upload, and is not saved as a choice until there is one.
  const [waiting, setWaiting] = useState(false)
  // A chosen image that the text does not show (a header image is often not in the body) still has its place in the list.
  const listed = value.image && !options.some((o) => o.id?.toLowerCase() === value.image?.toLowerCase())
    ? [{ src: `/api/uploads/${value.image}`, id: value.image, alt: '' }, ...options]
    : options
  const choose = (image: string) => { setWaiting(false); onChange({ ...value, mode: 'chosen', image }) }
  const send = async (file: File | undefined) => {
    if (!file || !upload) return
    setError(null)
    if (!IMAGE_TYPES.includes(file.type) || file.size > upload.maxBytes) return setError(`"${file.name}" cannot be used. Use ${limitText(upload.maxBytes)}`)
    setBusy(true)
    try {
      const id = uploadIdOf(await upload.send(file))
      if (id) choose(id)
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 412)) setError(e instanceof Error ? e.message : 'That image could not be uploaded. Try again.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <section aria-labelledby={`${ids}-heading`} className="grid gap-2">
      <h3 id={`${ids}-heading`} className={label}>Featured image</h3>
      <div role="radiogroup" aria-labelledby={`${ids}-heading`} className="grid gap-1">
        {MODES.map(({ mode, text }) => (
          <label key={mode} className="flex items-center gap-2 text-[14px]">
            <input type="radio" name={`${ids}-mode`} className="size-4 accent-(--brand)" checked={mode === 'chosen' ? value.mode === 'chosen' || waiting : value.mode === mode && !waiting} disabled={!editable || (mode === 'chosen' && !listed.length && !upload)} onChange={() => {
              if (mode !== 'chosen') { setWaiting(false); return onChange({ ...value, mode, image: null }) }
              const image = value.image ?? listed[0]?.id ?? null
              if (image) choose(image)
              else setWaiting(true)
            }} />
            {text}
          </label>
        ))}
      </div>
      {featured ? (
        <img src={featured.shown} alt="" className="max-h-40 w-full rounded-lg object-cover shadow-[inset_0_0_0_1px_var(--border)]" data-testid="featured-image" />
      ) : (
        <p className="text-[13px] text-muted-foreground">{value.mode === 'none' ? 'This page has no featured image.' : 'No image in the draft yet. Add one, or choose one below.'}</p>
      )}
      {(value.mode === 'chosen' || waiting) && (
        <div className="grid gap-2">
          {listed.length > 0 && (
            <ul className="grid grid-cols-3 gap-1.5" aria-label="Images to choose from">
              {listed.map((image) => (
                <li key={image.id}>
                  <button type="button" disabled={!editable} aria-pressed={image.id?.toLowerCase() === value.image?.toLowerCase()} aria-label={image.alt ? `Use ${image.alt}` : 'Use this image'} onClick={() => image.id && choose(image.id)} className="block aspect-square w-full overflow-hidden rounded-lg shadow-[inset_0_0_0_1px_var(--border)] aria-pressed:shadow-[inset_0_0_0_2px_var(--ring)] disabled:opacity-70">
                    <img src={addresses.shown(image.src)} alt="" className="size-full object-cover" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {editable && upload && (
            <>
              <input ref={picker} type="file" accept={IMAGE_TYPES.join(',')} hidden onChange={(e) => { void send(e.target.files?.[0]); e.target.value = '' }} />
              <button type="button" className="btn justify-center" disabled={busy} title={limitText(upload.maxBytes)} onClick={() => picker.current?.click()}><ImagePlus className="size-4" />{busy ? 'Uploading…' : 'Upload a new image'}</button>
            </>
          )}
          {error && <p role="alert" className="text-[12.5px] text-destructive">{error}</p>}
        </div>
      )}
      {featured && (
        <div className="grid gap-1">
          <label htmlFor={`${ids}-alt`} className={label}>Alt text</label>
          <Text id={`${ids}-alt`} aria-describedby={`${ids}-alt-note`} value={value.alt || featured.alt} maxLength={ALT_MAX} disabled={!editable} placeholder="What the image shows" onChange={(alt) => onChange({ ...value, alt })} />
          <span id={`${ids}-alt-note`} className="text-[12.5px] text-muted-foreground">{value.alt ? 'Set for the featured image.' : 'From the image in the draft, until you change it.'}</span>
        </div>
      )}
    </section>
  )
}

function Excerpt({ value, editable, onChange }: { value: string; editable: boolean; onChange: (excerpt: string) => void }) {
  const ids = useId()
  const have = Array.from(value).length
  return (
    <section className="grid gap-1.5">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <label htmlFor={`${ids}-excerpt`} className={label}>Excerpt</label>
        {/* A plain count: the excerpt is not scored, so it has no range and no colour. */}
        <span id={`${ids}-count`} className="ml-auto text-[12.5px] text-muted-foreground tabular-nums">{have.toLocaleString('en-AU')} characters</span>
      </div>
      <textarea id={`${ids}-excerpt`} aria-describedby={`${ids}-count`} rows={4} className={`${field} resize-y leading-normal`} value={value} maxLength={EXCERPT_MAX} disabled={!editable} placeholder="A short summary for archive pages and feeds" onChange={(e) => onChange(e.target.value)} />
    </section>
  )
}

/**
 * The page's own fields that are not part of the search result: the featured image with its alt
 * text, and the excerpt. One scrolling card, so a short screen reaches all of it. None of it is scored.
 */
export function PropertiesPane({ brief, meta, slug, keyword, host, siteName, doc, addresses, value, editable, onChange, upload, onJump, children }: {
  brief: Pick<Brief, 'checks'>
  meta: PageMeta
  slug: string
  keyword: string
  host?: string
  siteName?: string
  doc: JSONContent
  addresses: ImageAddresses
  value: Properties
  editable: boolean
  onChange: (next: Properties) => void
  upload?: { send: (file: File) => Promise<string>; maxBytes: number }
  onJump: () => void
  /** The WordPress section, where the person may see it. */
  children?: ReactNode
}) {
  return (
    <div className="card flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto p-4" data-testid="properties-pane">
      <Preview brief={brief} meta={meta} slug={slug} keyword={keyword} host={host} siteName={siteName} onJump={onJump} />
      <Featured value={value} doc={doc} addresses={addresses} editable={editable} onChange={onChange} upload={upload} />
      <Excerpt value={value.excerpt} editable={editable} onChange={(excerpt) => onChange({ ...value, excerpt })} />
      {children}
      <p className="text-[12.5px] text-muted-foreground">None of this is scored.</p>
    </div>
  )
}
