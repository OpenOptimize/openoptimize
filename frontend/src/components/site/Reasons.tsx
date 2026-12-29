// Why a page is worth working on, in a word or two for the list and in full for its panel.
import { count, plural, shown } from '@/lib/sites'
import type { Opportunity, Reason } from '@/lib/types'

export const REASONS: Record<Reason, string> = { losing: 'Losing clicks', close: 'Close to the top' }

/** Every reason on one line, with one capital. */
export const reasonsLine = (why: Reason[]) => why.map((w, i) => (i ? REASONS[w].toLowerCase() : REASONS[w])).join(', ')

const said = (row: Opportunity, why: Reason) => (why === 'losing'
  ? `Clicks fell from ${count(row.before!.clicks)} to ${count(row.now!.clicks)}.`
  : `Position ${shown(row.now!.position, 'position')}, with ${plural(row.now!.impressions, 'impression')}.`)

/** `rate` is the share of people who click on this site at position 3. */
export function WhyWork({ row, rate }: { row: Opportunity; rate: number | null }) {
  const e = row.estimate
  const keyword = e?.then != null && e.then - e.now! >= e.lost
  return (
    <section>
      <h3 className="mb-1 font-medium">Why work on this</h3>
      <ul className="space-y-1">{row.why.map((w) => <li key={w}><span className="font-medium">{REASONS[w]}.</span> <span className="text-muted-foreground">{said(row, w)}</span></li>)}</ul>
      {e && e.clicks > 0 && (
        <p className="mt-2">
          <span className="font-medium">Could bring about {plural(e.clicks, 'more click')} in 28 days.</span>{' '}
          <span className="text-muted-foreground">
            {keyword
              ? `An estimate: ${plural(e.impressions!, 'impression')} for “${row.keyword}” × ${(rate! * 100).toFixed(1)}%, your site’s CTR at position 3, is ${plural(e.then!, 'click')}. It gets ${count(e.now!)} now.`
              : 'An estimate: what it lost since the 28 days before.'}
          </span>
        </p>
      )}
      {!e && <p className="mt-2 text-muted-foreground">Too little data to estimate the clicks it could bring.</p>}
    </section>
  )
}
