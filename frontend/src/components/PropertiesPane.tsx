import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { JSONContent } from '@tiptap/react'
import { ChevronDown, ImagePlus } from 'lucide-react'
import { SiteMark } from './SiteIcon'
import { guides, type Brief, type PageMeta } from '@openoptimize/scorer'
import { ApiError } from '@/lib/api'
import { cutTo } from '@/lib/cut'
import { uploadIdOf, type ImageAddresses } from '@/lib/image-address'
import { IMAGE_TYPES, limitText } from '@/lib/image'
import { ALT_MAX, EXCERPT_MAX, SOCIAL_DESCRIPTION_MAX, SOCIAL_TITLE_MAX, choices, featuredOf, socialImageOf, socialSet, type DraftImage, type FeaturedMode, type Properties } from '@/lib/properties'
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

type Uploading = { send: (file: File) => Promise<string>; maxBytes: number }

const alike = (a: string | null, b: string | null) => a?.toLowerCase() === b?.toLowerCase()

/** The images to choose from: the draft's own, after any chosen already that the text does not show (a header image is often not in the body). */
function listOf(doc: JSONContent, addresses: ImageAddresses, chosen: (string | null)[]): DraftImage[] {
  const options = choices(doc, addresses.owns)
  const more = chosen.filter((id, n): id is string => id !== null && !options.some((o) => alike(o.id, id)) && chosen.findIndex((other) => alike(other, id)) === n)
  return [...more.map((id) => ({ src: `/api/uploads/${id}`, id, alt: '' })), ...options]
}

/** The images that can be chosen, and a way to add one. */
function Picker({ name, listed, chosen, addresses, editable, upload, onChoose }: { name: string; listed: DraftImage[]; chosen: string | null; addresses: ImageAddresses; editable: boolean; upload?: Uploading; onChoose: (image: string) => void }) {
  const picker = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const send = async (file: File | undefined) => {
    if (!file || !upload) return
    setError(null)
    if (!IMAGE_TYPES.includes(file.type) || file.size > upload.maxBytes) return setError(`"${file.name}" cannot be used. Use ${limitText(upload.maxBytes)}`)
    setBusy(true)
    try {
      const id = uploadIdOf(await upload.send(file))
      if (id) onChoose(id)
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 412)) setError(e instanceof Error ? e.message : 'That image could not be uploaded. Try again.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="grid gap-2">
      {listed.length > 0 && (
        <ul className="grid grid-cols-3 gap-1.5" aria-label={name}>
          {listed.map((image) => (
            <li key={image.id}>
              <button type="button" disabled={!editable} aria-pressed={alike(image.id, chosen)} aria-label={image.alt ? `Use ${image.alt}` : 'Use this image'} onClick={() => image.id && onChoose(image.id)} className="block aspect-square w-full overflow-hidden rounded-lg shadow-[inset_0_0_0_1px_var(--border)] aria-pressed:shadow-[inset_0_0_0_2px_var(--ring)] disabled:opacity-70">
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
  )
}

function Featured({ value, doc, addresses, editable, onChange, upload }: { value: Properties; doc: JSONContent; addresses: ImageAddresses; editable: boolean; onChange: (patch: Partial<Properties>) => void; upload?: Uploading }) {
  const ids = useId()
  const featured = featuredOf(value, doc, addresses)
  // "Choose an image" with nothing to choose yet waits for an upload, and is not saved as a choice until there is one.
  const [waiting, setWaiting] = useState(false)
  const listed = listOf(doc, addresses, [value.image, value.socialImage])
  const choose = (image: string) => { setWaiting(false); onChange({ mode: 'chosen', image }) }
  return (
    <section aria-labelledby={`${ids}-heading`} className="grid gap-2">
      <h3 id={`${ids}-heading`} className={label}>Featured image</h3>
      <div role="radiogroup" aria-labelledby={`${ids}-heading`} className="grid gap-1">
        {MODES.map(({ mode, text }) => (
          <label key={mode} className="flex items-center gap-2 text-[14px]">
            <input type="radio" name={`${ids}-mode`} className="size-4 accent-(--brand)" checked={mode === 'chosen' ? value.mode === 'chosen' || waiting : value.mode === mode && !waiting} disabled={!editable || (mode === 'chosen' && !listed.length && !upload)} onChange={() => {
              if (mode !== 'chosen') { setWaiting(false); return onChange({ mode, image: null }) }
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
      {(value.mode === 'chosen' || waiting) && <Picker name="Images to choose for the featured image" listed={listed} chosen={value.image} addresses={addresses} editable={editable} upload={upload} onChoose={choose} />}
      {featured && (
        <div className="grid gap-1">
          <label htmlFor={`${ids}-alt`} className={label}>Alt text</label>
          <Text id={`${ids}-alt`} aria-describedby={`${ids}-alt-note`} value={value.alt || featured.alt} maxLength={ALT_MAX} disabled={!editable} placeholder="What the image shows" onChange={(alt) => onChange({ alt })} />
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

// About as much as a link preview shows before it cuts. Each site has its own limit.
const SHARED_TITLE = 70
const SHARED_DESCRIPTION = 110

/** How the page looks when its address is shared. Folded until used, as the page's own title, description and image usually do. */
function Social({ value, meta, host, doc, addresses, editable, onChange, upload }: { value: Properties; meta: PageMeta; host?: string; doc: JSONContent; addresses: ImageAddresses; editable: boolean; onChange: (patch: Partial<Properties>) => void; upload?: Uploading }) {
  const ids = useId()
  const used = socialSet(value)
  const [open, setOpen] = useState(used)
  // An import can fill them in while this is folded. Emptying them doesn't fold it under the cursor.
  useEffect(() => { if (used) setOpen(true) }, [used])
  const [waiting, setWaiting] = useState(false)
  const image = socialImageOf(value, doc, addresses)
  const listed = listOf(doc, addresses, [value.socialImage, value.image])
  const choose = (socialImage: string) => { setWaiting(false); onChange({ socialImage }) }
  const title = cutTo(value.socialTitle.trim() || meta.title, SHARED_TITLE)
  const description = cutTo(value.socialDescription.trim() || meta.description, SHARED_DESCRIPTION)
  const choosing = value.socialImage !== null || waiting
  const radio = 'size-4 accent-(--brand)'
  return (
    <section aria-labelledby={`${ids}-heading`} className="grid gap-2" data-testid="social-sharing">
      <h3 id={`${ids}-heading`} className={label}>
        <button type="button" aria-expanded={open} aria-controls={open ? `${ids}-fields` : undefined} onClick={() => setOpen(!open)} className="-mt-1 flex w-full items-center gap-1.5 rounded-lg py-1 text-left hover:text-foreground">
          Social sharing
          <ChevronDown className={`ml-auto size-4 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
        </button>
      </h3>
      {open && (
        <div id={`${ids}-fields`} className="grid gap-3">
          <p id={`${ids}-note`} className="text-[13px] text-muted-foreground">Leave these blank to use the SEO title, meta description and featured image.</p>
          <figure aria-label="When shared" className="grid min-w-0 overflow-hidden rounded-lg shadow-[inset_0_0_0_1px_var(--border)]" data-testid="social-preview">
            {image
              ? <img src={image.shown} alt={image.alt} className="aspect-[1.91/1] w-full object-cover" />
              : <span className="grid aspect-[1.91/1] place-items-center bg-muted text-[13px] text-muted-foreground">No image</span>}
            <figcaption className="grid min-w-0 gap-0.5 px-3 py-2.5">
              <span className="truncate text-[12px] text-muted-foreground">{host || 'Your site'}</span>
              <span className={`break-words text-[14.5px] font-semibold leading-snug ${title ? '' : 'text-muted-foreground'}`}>{title || 'No SEO title yet'}</span>
              <span className="break-words text-[13px] leading-snug text-muted-foreground">{description || 'No meta description yet'}</span>
            </figcaption>
          </figure>
          <div className="grid gap-1.5">
            <label htmlFor={`${ids}-title`} className={label}>Social title</label>
            <input id={`${ids}-title`} aria-describedby={`${ids}-note`} className={field} value={value.socialTitle} maxLength={SOCIAL_TITLE_MAX} disabled={!editable} placeholder={meta.title.trim() || 'The SEO title'} onChange={(e) => onChange({ socialTitle: e.target.value })} />
          </div>
          <div className="grid gap-1.5">
            <label htmlFor={`${ids}-description`} className={label}>Social description</label>
            <textarea id={`${ids}-description`} aria-describedby={`${ids}-note`} rows={3} className={`${field} resize-y leading-normal`} value={value.socialDescription} maxLength={SOCIAL_DESCRIPTION_MAX} disabled={!editable} placeholder={meta.description.trim() || 'The meta description'} onChange={(e) => onChange({ socialDescription: e.target.value })} />
          </div>
          <div className="grid gap-2">
            <span id={`${ids}-image`} className={label}>Social image</span>
            <div role="radiogroup" aria-labelledby={`${ids}-image`} className="grid gap-1">
              <label className="flex items-center gap-2 text-[14px]">
                <input type="radio" name={`${ids}-mode`} className={radio} checked={!choosing} disabled={!editable} onChange={() => { setWaiting(false); onChange({ socialImage: null }) }} />
                Same as the featured image
              </label>
              <label className="flex items-center gap-2 text-[14px]">
                {/* Nothing is chosen for them: the first image is what the featured image is already. */}
                <input type="radio" name={`${ids}-mode`} className={radio} checked={choosing} disabled={!editable || (!listed.length && !upload)} onChange={() => setWaiting(true)} />
                Choose an image
              </label>
            </div>
            {choosing && <Picker name="Images to choose for the social image" listed={listed} chosen={value.socialImage} addresses={addresses} editable={editable} upload={upload} onChoose={choose} />}
          </div>
        </div>
      )}
    </section>
  )
}

/**
 * The page's own fields that are not part of the search result: the featured image with its alt
 * text, the excerpt, and how the page looks when it is shared. One scrolling card, so a short screen reaches all of it. None of it is scored.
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
  /** Only what changed: an image can finish uploading after something else here was edited. */
  onChange: (patch: Partial<Properties>) => void
  upload?: Uploading
  onJump: () => void
  /** The WordPress section, where the person may see it. */
  children?: ReactNode
}) {
  return (
    <div className="card flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto p-4" data-testid="properties-pane">
      <Preview brief={brief} meta={meta} slug={slug} keyword={keyword} host={host} siteName={siteName} onJump={onJump} />
      <Featured value={value} doc={doc} addresses={addresses} editable={editable} onChange={onChange} upload={upload} />
      <Excerpt value={value.excerpt} editable={editable} onChange={(excerpt) => onChange({ excerpt })} />
      <Social value={value} meta={meta} host={host} doc={doc} addresses={addresses} editable={editable} onChange={onChange} upload={upload} />
      {children}
      <p className="text-[12.5px] text-muted-foreground">None of this is scored.</p>
    </div>
  )
}
