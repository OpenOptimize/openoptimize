// Earlier versions of a draft: how the list reads, and what putting one back would change.
import type { JSONContent } from '@tiptap/react'
import type { Properties } from './properties'
import type { RestorePart, SavedBy, VersionLabel, VersionRow } from './types'

const time = new Intl.DateTimeFormat('en-AU', { hour: 'numeric', minute: '2-digit', hour12: true })
const date = new Intl.DateTimeFormat('en-AU', { weekday: 'short', day: 'numeric', month: 'short' })
const dateYear = new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })

export const timeOf = (at: string) => time.format(new Date(at))

const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

export function dayOf(at: string, now: Date = new Date()): string {
  const day = new Date(at)
  // Rounded, as a day with a clock change in it is not 24 hours.
  const ago = Math.round((startOf(now) - startOf(day)) / 86_400_000)
  if (ago === 0) return 'Today'
  if (ago === 1) return 'Yesterday'
  return (day.getFullYear() === now.getFullYear() ? date : dateYear).format(day)
}

export const whenOf = (at: string, now?: Date) => `${dayOf(at, now)}, ${timeOf(at)}`

const LABELS: Record<Exclude<VersionLabel['what'], 'named' | 'unsaved'>, string> = {
  imported: 'Imported from a web page',
  done: 'Marked as done',
  before_docs: 'Before a Google Docs sync',
  before_api: 'Before an API save',
  before_restore: 'Before a restore',
  sent: 'Sent to WordPress',
}

export function labelText(label: VersionLabel): string {
  if (label.what === 'named') return label.name ?? ''
  if (label.what === 'unsaved') return label.by ? `${label.by}’s unsaved copy` : 'An unsaved copy'
  return LABELS[label.what]
}
export const nameOf = (version: VersionRow) => version.labels.find((l) => l.what === 'named')?.name ?? ''

const ROUTES: Partial<Record<SavedBy['via'], string>> = { docs: 'Google Docs', api: 'the API' }

/** Who saved the text, and how where that was not the editor. Blank when it isn't known. */
export function personOf(saved: SavedBy): string {
  const who = saved.by || (saved.link ? 'Someone with a share link' : '')
  const route = ROUTES[saved.via]
  return who && route ? `${who}, through ${route}` : who || (route ? `Through ${route}` : '')
}

const FOLD = 10 * 60_000

/** A row of the list: the newest of a run of automatic versions, with the rest folded behind it. */
export type Row = { version: VersionRow; folded: VersionRow[] }

/** The versions by day, newest first. Automatic ones by the same person within ten minutes are one row. */
export function byDay(versions: VersionRow[], now: Date = new Date()): { day: string; rows: Row[] }[] {
  const days: { day: string; rows: Row[] }[] = []
  for (const version of versions) {
    const day = dayOf(version.at, now)
    let group = days.at(-1)
    if (group?.day !== day) days.push((group = { day, rows: [] }))
    const last = group.rows.at(-1)
    const folds = last && !last.version.labels.length && !version.labels.length
      && personOf(last.version) === personOf(version)
      && Date.parse(last.version.at) - Date.parse(version.at) <= FOLD
    if (folds) last.folded.push(version)
    else group.rows.push({ version, folded: [] })
  }
  return days
}

/** What a restore can put back, as either side of it stands. */
export type Held = { doc: JSONContent; words: number; title: string; description: string; slug: string; props: Properties; ticked: string[]; missing: string[] }
export type Difference = { part: RestorePart; label: string; detail: string; on: boolean }

const PARTS: { part: RestorePart; label: string }[] = [
  { part: 'text', label: 'Draft text' },
  { part: 'seo_title', label: 'SEO title' },
  { part: 'description', label: 'Meta description' },
  { part: 'excerpt', label: 'Excerpt' },
  { part: 'featured', label: 'Featured image' },
  { part: 'social', label: 'Social sharing' },
  { part: 'facts', label: 'Marked facts' },
  { part: 'slug', label: 'Slug' },
]

/** The part as one string, to compare. */
function partOf(held: Held, part: RestorePart): string {
  const { props } = held
  switch (part) {
    case 'text': return JSON.stringify(held.doc)
    case 'seo_title': return held.title
    case 'description': return held.description
    case 'slug': return held.slug
    case 'excerpt': return props.excerpt
    case 'featured': return JSON.stringify([props.mode, props.image?.toLowerCase() ?? null, props.alt])
    case 'social': return JSON.stringify([props.socialTitle, props.socialDescription, props.socialImage?.toLowerCase() ?? null])
    case 'facts': return JSON.stringify([[...held.ticked].sort(), [...held.missing].sort()])
  }
}

const FEATURED: Record<Properties['mode'], string> = { first: 'The first image in the draft', none: 'No image', chosen: 'A chosen image' }
const count = (n: number) => n.toLocaleString('en-AU')
const facts = (held: Held) => held.ticked.length + held.missing.length

/** Whether the draft has a post in WordPress, sent or linked by hand. `unknown` when that could not be read. */
export type InWordPress = 'yes' | 'no' | 'unknown'
const LEFT_OUT: Record<Exclude<InWordPress, 'no'>, string> = {
  yes: 'Left out, because this draft is in WordPress, where a new slug can change the page’s address.',
  unknown: 'Left out, because OpenOptimize couldn’t check whether this draft is in WordPress, where a new slug can change the page’s address.',
}

function detailOf(then: Held, now: Held, part: RestorePart, inWordPress: InWordPress): string {
  const words = (text: string) => text.trim() || 'Empty'
  switch (part) {
    case 'text': return `${count(then.words)} words, now ${count(now.words)}`
    case 'seo_title': return words(then.title)
    case 'description': return words(then.description)
    case 'excerpt': return words(then.props.excerpt)
    case 'featured': return FEATURED[then.props.mode]
    case 'social': return then.props.socialTitle.trim() || then.props.socialDescription.trim() || (then.props.socialImage ? 'A chosen image' : 'Nothing set')
    case 'facts': return `${count(facts(then))} marked, now ${count(facts(now))}`
    case 'slug': {
      const slug = then.slug ? `/${then.slug}` : 'Empty'
      return inWordPress === 'no' ? slug : `${slug}. ${LEFT_OUT[inWordPress]}`
    }
  }
}

/** What differs between a version and the draft, and the parts that don't. */
export function differences(then: Held, now: Held, inWordPress: InWordPress): { differ: Difference[]; same: string[] } {
  const differ: Difference[] = []
  const same: string[] = []
  for (const { part, label } of PARTS) {
    if (partOf(then, part) === partOf(now, part)) same.push(label)
    else differ.push({ part, label, detail: detailOf(then, now, part, inWordPress), on: part !== 'slug' || inWordPress === 'no' })
  }
  return { differ, same }
}

/** The parts that are the same in both, as a sentence. */
export function sameText(same: string[]): string {
  if (!same.length) return ''
  const [first = '', ...rest] = same.map((label, i) => (i ? label.replace(/^(?!SEO)./, (c) => c.toLowerCase()) : label))
  const last = rest.pop()
  return last === undefined ? `${first} is the same in both.` : `${[first, ...rest].join(', ')} and ${last} are the same in both.`
}

/** The score at the time beside today's, in words. */
export function scoreText(then: number | null, now: number | null, briefChanged: boolean): string {
  if (now === null) return then === null ? 'Working out the score…' : `Scored ${then} at the time.`
  if (then === null) return `Score ${now} today. It was not scored at the time.`
  if (then === now) return `Score ${now}.`
  return `Scored ${then} at the time. ${briefChanged ? 'The brief has changed since, and it is now' : 'With today’s scoring rules it is'} ${now}.`
}

/** Everything beside the text that differs between two drafts, each as text to compare. */
export function changedParts(before: Held, after: Held): { label: string; was: string; is: string }[] {
  const image = (mode: string, id: string | null) => (mode === 'chosen' ? `A chosen image${id ? ` (${id.slice(0, 8)})` : ''}` : mode === 'none' ? 'No image' : 'The first image in the draft')
  const social = (held: Held) => (held.props.socialImage ? image('chosen', held.props.socialImage) : 'The featured image')
  const both = (label: string, of: (held: Held) => string) => ({ label, was: of(before), is: of(after) })
  const list = (held: Held) => [...held.ticked, ...held.missing.map((fact) => `Missing: ${fact}`)].sort().join('\n')
  return [
    both('SEO title', (h) => h.title),
    both('Meta description', (h) => h.description),
    both('Slug', (h) => (h.slug ? `/${h.slug}` : '')),
    both('Excerpt', (h) => h.props.excerpt),
    both('Featured image', (h) => image(h.props.mode, h.props.image)),
    both('Featured image alt text', (h) => h.props.alt),
    both('Social title', (h) => h.props.socialTitle),
    both('Social description', (h) => h.props.socialDescription),
    both('Social image', social),
    both('Marked facts', list),
  ].filter(({ was, is }) => was !== is)
}
