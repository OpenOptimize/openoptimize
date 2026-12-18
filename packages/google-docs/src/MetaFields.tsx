import { chars, guides, status, type Brief, type Guide, type PageMeta } from '@openoptimize/scorer'

// Far longer than a search result shows. Matches the server's own limits.
const TITLE_MAX = 300
const DESCRIPTION_MAX = 1000
const NO_WEIGHT = "A guide only: structure carries no weight in this brief's split"

/** How long it is against the length to aim for, coloured like a term when the brief scores it. */
function Length({ text, guide, scored, unweighted }: { text: string; guide: Guide; scored: boolean; unweighted: boolean }) {
  const aim = guide.min === guide.max ? `${guide.min}` : `${guide.min} to ${guide.max}`
  const have = chars(text)
  return (
    <span
      className="oo-tag ml-auto"
      data-status={scored ? status(have, guide.min, guide.max) : undefined}
      title={
        unweighted
          ? NO_WEIGHT
          : !scored
            ? 'A guide only: this brief does not score it'
            : guide.general
              ? 'Scored: a general guide, as too few search results had one to go by'
              : 'Scored: the range the search results show for this keyword'
      }
    >
      <b>{have}</b> of {aim} characters
    </span>
  )
}

/** One line for the main view: how far along the two fields are. */
export function metaSummary(meta: PageMeta): string {
  if (!meta.title.trim() && !meta.description.trim()) return 'Not written yet'
  return `Title ${chars(meta.title)} · description ${chars(meta.description)}`
}

/** The page's SEO title and meta description, saved with the draft on Sync. */
export function MetaPanel({
  brief,
  meta,
  editable,
  onChange,
}: {
  brief: Brief
  meta: PageMeta
  editable: boolean
  onChange: (meta: PageMeta) => void
}) {
  const { title, description, scored: checked } = guides(brief)
  // With structure at 0%, the length checks still run but cannot move the score.
  const unweighted = checked && brief.weights?.structure === 0
  const scored = checked && !unweighted
  const field =
    'w-full rounded-lg border bg-(--panel) px-2.5 py-1.5 text-[12.5px] outline-none focus:border-(--ring) disabled:opacity-70'
  return (
    <div className="space-y-3">
      <label className="block space-y-1.5">
        <span className="flex items-center gap-2">
          <span className="text-[11.5px] font-semibold text-(--muted-foreground)">SEO title</span>
          <Length text={meta.title} guide={title} scored={scored} unweighted={unweighted} />
        </span>
        <input
          aria-label="SEO title"
          className={field}
          value={meta.title}
          maxLength={TITLE_MAX}
          disabled={!editable}
          placeholder="The title search results show"
          onChange={(e) => onChange({ ...meta, title: e.target.value })}
        />
      </label>
      <label className="block space-y-1.5">
        <span className="flex items-center gap-2">
          <span className="text-[11.5px] font-semibold text-(--muted-foreground)">Meta description</span>
          <Length text={meta.description} guide={description} scored={scored} unweighted={unweighted} />
        </span>
        <textarea
          aria-label="Meta description"
          rows={5}
          className={`${field} resize-none leading-normal`}
          value={meta.description}
          maxLength={DESCRIPTION_MAX}
          disabled={!editable}
          placeholder="The summary under the title in search results"
          onChange={(e) => onChange({ ...meta, description: e.target.value })}
        />
      </label>
      <p className="text-[11px] leading-snug text-(--muted-foreground)">
        {!scored
          ? 'A guide only: this brief does not score them. '
          : ''}
        {editable ? 'Saved to OpenOptimize with the draft when you sync.' : 'Written in OpenOptimize.'}
      </p>
    </div>
  )
}
