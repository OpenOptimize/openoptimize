import { useId, useLayoutEffect, useRef } from 'react'
import { chars, guides, status, type Brief, type Guide, type PageMeta } from '@openoptimize/scorer'

// Far longer than a search result shows. Matches the server's own limits.
const TITLE_MAX = 300
const DESCRIPTION_MAX = 1000
const NO_WEIGHT = "A guide only: structure carries no weight in this brief's split"

/** How long it is against the length to aim for. Coloured like a term when the brief scores it. */
function Length({ text, guide, scored, unweighted, id }: { text: string; guide: Guide; scored: boolean; unweighted: boolean; id: string }) {
  const have = chars(text)
  const aim = guide.min === guide.max ? `${guide.min}` : `${guide.min} to ${guide.max}`
  return (
    <span id={id} className="tag ml-auto" data-status={scored ? status(have, guide.min, guide.max) : undefined} title={unweighted ? NO_WEIGHT : !scored ? 'A guide only: this brief does not score it' : guide.general ? 'Scored: a general guide, as too few search results had one to go by' : 'Scored: the range the search results show for this keyword'}>
      <b>{have}</b> of {aim} characters
    </span>
  )
}

/** The page's SEO title and meta description, written above the draft. */
export function MetaFields({ brief, meta, editable, onChange }: { brief: Brief; meta: PageMeta; editable: boolean; onChange: (meta: PageMeta) => void }) {
  const ids = useId()
  const { title, description, scored: checked } = guides(brief)
  // With structure at 0%, the length checks still run but cannot move the score.
  const unweighted = checked && brief.weights?.structure === 0
  const scored = checked && !unweighted
  const area = useRef<HTMLTextAreaElement>(null)
  // The description grows with what is typed, so all of it stays in view.
  useLayoutEffect(() => {
    const el = area.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${el.scrollHeight}px`
  }, [meta.description])
  const field = 'w-full rounded-lg bg-transparent px-2.5 py-1.5 text-[14.5px] shadow-[inset_0_0_0_1px_var(--border)] outline-none placeholder:text-muted-foreground focus-visible:shadow-[inset_0_0_0_1.5px_var(--ring)] disabled:opacity-70'
  return (
    <section aria-label="SEO title and meta description" className="mx-auto mb-10 grid max-w-(--prose-width) gap-3">
      <div className="grid gap-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <label htmlFor={`${ids}-title`} className="text-[12.5px] font-semibold text-muted-foreground">SEO title</label>
          <Length text={meta.title} guide={title} scored={scored} unweighted={unweighted} id={`${ids}-title-length`} />
        </div>
        <input id={`${ids}-title`} aria-describedby={`${ids}-title-length`} className={field} value={meta.title} maxLength={TITLE_MAX} disabled={!editable} placeholder="The title search results show for this page" onChange={(e) => onChange({ ...meta, title: e.target.value })} />
      </div>
      <div className="grid gap-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <label htmlFor={`${ids}-description`} className="text-[12.5px] font-semibold text-muted-foreground">Meta description</label>
          <Length text={meta.description} guide={description} scored={scored} unweighted={unweighted} id={`${ids}-description-length`} />
        </div>
        <textarea ref={area} id={`${ids}-description`} aria-describedby={`${ids}-description-length`} rows={2} className={`${field} resize-none leading-normal`} value={meta.description} maxLength={DESCRIPTION_MAX} disabled={!editable} placeholder="The summary under the title in search results" onChange={(e) => onChange({ ...meta, description: e.target.value })} />
      </div>
    </section>
  )
}
