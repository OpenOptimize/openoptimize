import { useEffect, useId, useLayoutEffect, useRef } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { chars, guides, status, type Brief, type Guide, type PageMeta } from '@openoptimize/scorer'
import { useRememberedOpen } from '@/lib/remember'
import { savedSlug, slugOf, tooLong, typedSlug } from '@/lib/slug'

// Far longer than a search result shows. Matches the server's own limits.
const TITLE_MAX = 300
const DESCRIPTION_MAX = 1000
const NO_WEIGHT = "A guide only: structure carries no weight in this brief's split"
// Shown or folded to one line, remembered per browser.
const KEY = 'openoptimize.seo-fields'

/** How long it is against the length to aim for. Coloured like a term when the brief scores it. */
function Length({ text, guide, scored, unweighted, id, className = 'ml-auto' }: { text: string; guide: Guide; scored: boolean; unweighted: boolean; id?: string; className?: string }) {
  const have = chars(text)
  const aim = guide.min === guide.max ? `${guide.min}` : `${guide.min} to ${guide.max}`
  return (
    <span id={id} className={`tag ${className}`} data-status={scored ? status(have, guide.min, guide.max) : undefined} title={unweighted ? NO_WEIGHT : !scored ? 'A guide only: this brief does not score it' : guide.general ? 'Scored: a general guide, as too few search results had one to go by' : 'Scored: the range the search results show for this keyword'}>
      <b>{have}</b> of {aim} characters
    </span>
  )
}

/** The page's SEO title, meta description and slug, written above the draft. The slug is not scored. */
export function MetaFields({ brief, meta, editable, onChange, slug = '', keyword = '', onSlug }: { brief: Brief; meta: PageMeta; editable: boolean; onChange: (meta: PageMeta) => void; slug?: string; keyword?: string; onSlug?: (slug: string) => void }) {
  const ids = useId()
  const { title, description, scored: checked } = guides(brief)
  // With structure at 0%, the length checks still run but cannot move the score.
  const unweighted = checked && brief.weights?.structure === 0
  const scored = checked && !unweighted
  const area = useRef<HTMLTextAreaElement>(null)
  const [open, setOpen] = useRememberedOpen(KEY)
  // The description grows with what is typed, so all of it stays in view.
  useLayoutEffect(() => {
    const el = area.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [meta.description, open])
  // The button pressed is replaced by its opposite, so keep the keyboard on it.
  const toggle = useRef<HTMLButtonElement>(null)
  const pressed = useRef(false)
  useEffect(() => {
    if (pressed.current) toggle.current?.focus()
    pressed.current = false
  }, [open])
  const fold = (next: boolean) => {
    pressed.current = true
    setOpen(next)
  }
  const fromKeyword = slugOf(keyword)
  // Rewriting what is typed (a space to a hyphen, a capital to lower case) would send the cursor to the end.
  const slugInput = useRef<HTMLInputElement>(null)
  // The slug as it was before a composition began, to go back to when its commit is refused.
  const before = useRef(slug)
  // A full slug is never cut at its end by an edit in the middle; the edit is refused, once it is typed
  // (not while an input method is still composing, as its working text is longer than what it commits).
  // Text added at the end is only cut where it is added, as nothing that was there is lost.
  const refuses = (el: HTMLInputElement) => tooLong(el.value) && (el.selectionStart ?? el.value.length) < el.value.length
  const refuse = (el: HTMLInputElement, base: string) => {
    // The box was already changed, so the cursor goes back to where it was before the edit.
    const back = Math.max((el.selectionStart ?? 0) - Math.max(el.value.length - base.length, 0), 0)
    el.value = base
    putCaret(back)
    if (base !== slug) onSlug?.(base)
  }
  // Takes what is in the box as the slug, and keeps the cursor where the writer had it.
  const settle = (el: HTMLInputElement, base: string) => {
    if (refuses(el)) return refuse(el, base)
    putCaret(typedSlug(el.value.slice(0, el.selectionStart ?? el.value.length)).length)
    onSlug?.(typedSlug(el.value))
  }
  const putCaret = (at: number) => {
    // After React has written the value back, which it does even when the slug did not change.
    queueMicrotask(() => {
      const el = slugInput.current
      if (el && el === document.activeElement) el.setSelectionRange(at, at)
    })
  }
  const field = 'w-full rounded-lg bg-transparent px-2.5 py-1.5 text-[14.5px] shadow-[inset_0_0_0_1px_var(--border)] outline-none placeholder:text-muted-foreground focus-visible:shadow-[inset_0_0_0_1.5px_var(--ring)] disabled:opacity-70'
  const label = 'text-[12.5px] font-semibold text-muted-foreground'
  if (!open) {
    // Folded: one line, so it is still plain that the fields are there and how long they are.
    return (
      <section aria-label="SEO title and meta description" className="mx-auto mb-8 max-w-(--prose-width)">
        {/* Named for what it does; the lengths it shows are read as its description. */}
        <button ref={toggle} type="button" aria-expanded={false} aria-label="Show SEO title and meta description" aria-describedby={`${ids}-summary`} onClick={() => fold(true)} className="-ml-7 flex max-w-[calc(100%+1.75rem)] items-center gap-2 rounded-lg py-0.5 pl-1 pr-1.5 text-left hover:bg-accent max-md:-ml-1 max-md:max-w-full">
          <ChevronRight aria-hidden className="size-4 flex-none text-muted-foreground" />
          <span id={`${ids}-summary`} className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <span className={label}>SEO title</span>
            <Length text={meta.title} guide={title} scored={scored} unweighted={unweighted} className="" />
            <span className={`${label} ml-2`}>Meta description</span>
            <Length text={meta.description} guide={description} scored={scored} unweighted={unweighted} className="" />
            {savedSlug(slug) && <span className={`${label} ml-2 font-mono`}>{`/${savedSlug(slug)}`}</span>}
          </span>
        </button>
      </section>
    )
  }
  return (
    <section id={`${ids}-fields`} aria-label="SEO title and meta description" className="mx-auto mb-10 grid max-w-(--prose-width) gap-3">
      <div className="grid gap-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <button ref={toggle} type="button" aria-expanded aria-controls={`${ids}-fields`} aria-label="Hide SEO title and meta description" title="Hide" onClick={() => fold(false)} className="-ml-8 max-md:-ml-1 grid size-6 flex-none place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
            <ChevronDown className="size-4" />
          </button>
          <label htmlFor={`${ids}-title`} className={label}>SEO title</label>
          <Length text={meta.title} guide={title} scored={scored} unweighted={unweighted} id={`${ids}-title-length`} />
        </div>
        <input id={`${ids}-title`} aria-describedby={`${ids}-title-length`} className={field} value={meta.title} maxLength={TITLE_MAX} disabled={!editable} placeholder="The title search results show for this page" onChange={(e) => onChange({ ...meta, title: e.target.value })} />
      </div>
      <div className="grid gap-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <label htmlFor={`${ids}-description`} className={label}>Meta description</label>
          <Length text={meta.description} guide={description} scored={scored} unweighted={unweighted} id={`${ids}-description-length`} />
        </div>
        <textarea ref={area} id={`${ids}-description`} aria-describedby={`${ids}-description-length`} rows={2} className={`${field} resize-none leading-normal`} value={meta.description} maxLength={DESCRIPTION_MAX} disabled={!editable} placeholder="The summary under the title in search results" onChange={(e) => onChange({ ...meta, description: e.target.value })} />
      </div>
      <div className="grid gap-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <label htmlFor={`${ids}-slug`} className={label}>Slug</label>
          <span id={`${ids}-slug-note`} className="text-[12.5px] text-muted-foreground">The page address. Not scored.</span>
          {editable && fromKeyword && slug !== fromKeyword && (
            <button type="button" className="ml-auto rounded-md px-1.5 py-0.5 text-[12.5px] font-semibold text-muted-foreground hover:bg-accent hover:text-foreground" onClick={() => { onSlug?.(fromKeyword); slugInput.current?.focus(); putCaret(fromKeyword.length) }}>
              Use the keyword
            </button>
          )}
        </div>
        <div className="relative">
          <span aria-hidden className="pointer-events-none absolute inset-y-0 left-2.5 grid select-none place-items-center text-[14.5px] text-muted-foreground">/</span>
          <input ref={slugInput} id={`${ids}-slug`} aria-describedby={`${ids}-slug-note`} className={`${field} pl-5`} value={slug} disabled={!editable} placeholder={fromKeyword || 'page-address'} autoCapitalize="none" autoCorrect="off" spellCheck={false} onChange={(e) => { if (!(e.nativeEvent as InputEvent).isComposing) return settle(e.target, slug); onSlug?.(e.target.value) }} onCompositionStart={() => { before.current = slug }} onCompositionEnd={(e) => settle(e.currentTarget, before.current)} onBlur={() => savedSlug(slug) !== slug && onSlug?.(savedSlug(slug))} />
        </div>
      </div>
    </section>
  )
}
