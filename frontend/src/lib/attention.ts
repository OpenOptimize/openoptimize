// What is said of a site that needs attention (docs/decisions/0222). The server decides which do.
import { lengthOf, plusDays, spelled } from './days'
import { shown, valueOf } from './sites'
import type { SiteFall } from './types'

const percent = (part: number, whole: number) => Math.round((part / whole) * 100)

export const fallOf = ({ lost, before }: SiteFall) => `${lost.toLocaleString('en-AU')} fewer clicks (${percent(lost, before.clicks)}%)`

/** Why, in a line. */
export function reasonOf({ cause, now, before }: SiteFall): string {
  if (!now.impressions) return 'Not shown in search at all'
  const less = `Shown ${percent(before.impressions - now.impressions, before.impressions)}% less`
  const clicked = `CTR went from ${shown(valueOf(before, 'ctr'), 'ctr')} to ${shown(valueOf(now, 'ctr'), 'ctr')}`
  const lower = before.position !== null && now.position !== null && now.position - before.position >= 1
    ? `, position from ${shown(before.position, 'position')} to ${shown(now.position, 'position')}` : ''
  if (cause === 'shown') return less + (lower && `. Position went${lower.slice(', position'.length)}`)
  return cause === 'clicked' ? `Clicked less when shown: ${clicked}${lower}` : `${less}, and ${clicked}${lower}`
}

/** The dates a site's own screens can show it on. They end on its last day with figures: up to then beside
 * as many days before, or everything when nothing has come in since the fall began. */
function over({ period, against, last }: SiteFall): string {
  if (last < period.start) return 'range=all&compare=none'
  const end = last < period.end ? last : period.end
  const days = lengthOf({ start: period.start, end })
  return `range=${spelled({ start: period.start, end })}&compare=${spelled({ start: against.start, end: plusDays(against.start, days - 1) })}`
}
export const toSite = (fall: SiteFall) => `/sites/${fall.site_id}/overview?${over(fall)}`
export const toPage = (fall: SiteFall) => `/sites/${fall.site_id}/search-console?${over(fall)}&by=pages${fall.last < fall.period.start ? '' : '&show=declining'}&open=${encodeURIComponent(fall.page!.address)}`

/** “A, B and 3 more”. */
export function some(names: string[], most = 2): string {
  if (names.length <= most + 1) return new Intl.ListFormat('en', { type: 'conjunction' }).format(names).replace(/, and /, ' and ')
  return `${names.slice(0, most).join(', ')} and ${names.length - most} more`
}
