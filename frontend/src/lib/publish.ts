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

/** The status to ask for in a post that was there before the draft: a page waiting for review goes on
 *  waiting, unless someone picked a status here. */
export const wantedFor = (wanted: string, chosen: boolean, current: string): string => (current === 'pending' && wanted === 'draft' && !chosen ? 'pending' : wanted)

/** From where to where a live page would move if it were given this slug. Null if it wouldn't, as on a
 *  site whose addresses don't have the slug in them. */
export function moving(link: string, was: string, slug: string): { was: string; now: string } | null {
  if (!link || !was || !slug || was === slug) return null
  const from = plainly(link).replace(/[?#].*$/, '')
  const parts = from.split('/')
  // The last, as a page can be under one with the same slug. Some end in `.html`.
  const at = parts.findLastIndex((part, n) => n > 2 && part.split('.')[0] === was)
  if (at < 0) return null
  return { was: from, now: parts.with(at, slug + parts[at].slice(was.length)).join('/') }
}

/** What one post of a type is called: "Page". A site connected before it said so has only "Pages". */
export function kindOf(to: SendChoice, type: string): string {
  const kind = to.post_types.find((t) => t.type === type)
  const plain: Record<string, string> = { post: 'Post', page: 'Page' }
  if (!kind) return plain[type] ?? type
  return kind.singular || (kind.name === `${plain[type]}s` ? plain[type] : kind.name)
}

/** One with an address someone may already use. */
export const hasAddress = (status: string) => status === 'publish' || status === 'private'

/** An address with letters outside a to z as they read. */
export const plainly = (address: string) => { try { return decodeURI(address) } catch { return address } }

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
