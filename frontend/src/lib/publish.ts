/** Which statuses a post can be given, and a site's own time in words. The server decides both;
 *  this is so the screen offers only what it will allow. See docs/decisions/0068. */
import type { SendChoice } from './types'

const UNPUBLISHED = ['draft', 'pending']
const LIVE = ['future', 'publish', 'private']
const GONE = ['trash', 'deleted', '']

/** One that only some may ask for, or change once it is so. A status a plugin made up counts. */
export const goesLive = (status: string) => ![...UNPUBLISHED, ...GONE].includes(status)

/** The status of the post there, if it is one an update builds on. */
export const standing = (status: string | undefined) => (status && !GONE.includes(status) ? status : '')

/** The status it will have once sent: what is published or private stays so. */
export function endsAs(wanted: string, current: string): string {
  if (!current || UNPUBLISHED.includes(current)) return wanted
  return current === 'future' && (wanted === 'future' || wanted === 'publish') ? wanted : current
}

/** Why this person can't have it live there, or nothing if they can. */
export function whyNotLive(to: SendChoice, type: string): string {
  if (!to.can_go_live) return 'Only owners and admins can publish live on this site, or change what is live there.'
  if (!to.post_types.find((t) => t.type === type)?.can_publish) return 'The WordPress user this site is connected as can’t publish.'
  return ''
}

/** What to offer for a post that is `current` there now. */
export function statusesFor(to: SendChoice, type: string, current: string): string[] {
  const live = !whyNotLive(to, type)
  if (!current || UNPUBLISHED.includes(current)) return live ? [...UNPUBLISHED, ...LIVE] : UNPUBLISHED
  return live && current === 'future' ? ['future', 'publish'] : [current]
}

/** "Pacific/Auckland" is "Auckland time", and "+10:00" is "UTC+10:00". */
export function zoneName(zone: string): string {
  if (/^[+-]/.test(zone)) return zone === '+00:00' ? 'UTC' : `UTC${zone}`
  const place = zone.split('/').at(-1)!.replaceAll('_', ' ')
  return place === 'UTC' ? 'UTC' : `${place} time`
}

/** "2027-01-05T09:00" by the site's clock, in words. It is never turned into this computer's time. */
export function siteTime(wall: string, zone: string): string {
  const at = new Date(`${wall}:00Z`)
  if (Number.isNaN(at.getTime())) return wall
  const day = at.toLocaleDateString('en-AU', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
  const time = at.toLocaleTimeString('en-AU', { hour: 'numeric', minute: '2-digit', timeZone: 'UTC' })
  return `${day} at ${time}, ${zoneName(zone)}`
}
