// The Links view's state: which of the site's pages the draft could link to. The scorer finds the
// places; this file only turns them into positions in the editor, and puts links in and takes them out.
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { Extension, useEditorState, type Editor, type JSONContent } from '@tiptap/react'
import { closeHistory, redo, undo } from '@tiptap/pm/history'
import type { Node } from '@tiptap/pm/model'
import { Plugin, PluginKey, TextSelection, type EditorState, type Transaction } from '@tiptap/pm/state'
import type { Mapping } from '@tiptap/pm/transform'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { sentenceAt, siteLinksIn, sourcedBlocksFromDoc, suggestLinksFromDoc, type LinkPlace, type LinkSource, type LinkTarget, type PMNode } from '@openoptimize/scorer'
import { startOf } from './terms'
import { useSaid } from './said'
import type { Linkers, Site } from './types'
import { useLoad } from './useLoad'

export type FoundPage = { address: string; title: string }
export type FoundPages = { pages: FoundPage[]; more: boolean }
/** Pages with every one of the words or, with `any`, those with any of them. */
export type FindPages = (words: string, any?: boolean) => Promise<FoundPages>

/** What the server gives: the pages worth checking, and what this draft has set aside. */
export type LinksData = {
  state: 'no_site' | 'no_brief' | 'unread' | 'ready'
  site: { id: string | null; name: string; home: string } | null
  read: number
  related: number
  targets: LinkTarget[]
  own: string[]
  /** The page someone said the draft is for. The server can know the draft's own page without that. */
  page: string | null
  skipped: string[]
}
/** Saying which site the brief is written for, and which of its pages. For someone who can change the brief. */
export type SiteChoice = {
  sites: Site[]
  choose: (id: string | null) => Promise<void>
  /** By the page's address, or null for none. */
  forPage: (address: string | null) => Promise<void>
}
/** Where a page's phrase for a link came from, in words. */
export const LINK_SOURCES: Record<LinkSource, string> = {
  keyword: 'The page’s target keyword', title: 'The page’s title', h1: 'The page’s main heading', h2: 'A subheading on the page', slug: 'The page’s address',
  search: 'A search the page is found for', term: 'A phrase the page uses often', other: 'Another phrase for the page',
}

/** Where the pages come from, and how one is skipped where this person may. */
export type LinksSource = {
  load: () => Promise<LinksData>
  skip?: (address: string, skipped: boolean) => Promise<{ skipped: string[] }>
  /** Any page of the site that was read, by its title or address. */
  find?: FindPages
  /** Other pages that already use this draft's name and don't link to it. */
  linkers?: () => Promise<Linkers>
  /** The screen that reads the site's pages, for someone who may. */
  pagesAt?: (site: string) => string
}

/** Words in the draft and the sentence around them. `from` and `to` are places in the editor. */
export type LinkSpot = { from: number; to: number; text: string; before: string; after: string }
export type LinkKind = 'good' | 'check' | 'none'
export type LinkRow = {
  address: string
  title: string
  kind: LinkKind
  state: 'open' | 'linked' | 'skipped'
  /** Every place it could be linked from, and which is shown: the one stepped to, or else the best. Where the link is, once it is linked. */
  places: LinkPlace[]
  at: number
  /** What was looked for, or words to try. `source` is null for a term of the brief. */
  phrase: string | null
  source: LinkSource | null
  impressions: number | null
  shared: string[]
  competes: boolean
  /** Whether the link at `places[0]` was put in from here, so it can be taken out again from here. */
  mine: boolean
}
/** `page` is the page's own address, where it is one of those listed. */
export type LinkInDraft = { address: string; page: string | null; title: string | null; place: LinkPlace }

/** Words the writer selected, to link by hand. `href` is where they lead now, where all of them are one link, and `replaces` every link a new one would take the place of. */
export type Picked = { from: number; to: number; text: string; href: string | null; replaces: string[] }

export type LinksTab = 'suggested' | 'draft' | 'skipped'
/** Where the person was in the view, kept while a phone's panel is away: the list, how many rows of each group, and the row left from. */
export type LinksPlace = { tab: LinksTab; shown: Record<LinkKind, number>; from: string | null }

export type LinksControl = {
  data: LinksData | null
  /** Set when the pages could not be loaded, or a skip was not saved. */
  failed: string
  error: string
  rows: LinkRow[]
  inDraft: LinkInDraft[]
  /** The kind each page linked here was listed under, so its row stays where it was. */
  added: Record<string, LinkKind>
  canEdit: boolean
  linkers?: LinksSource['linkers']
  pagesAt?: string
  choice?: SiteChoice
  view: RefObject<LinksPlace>
  spot: (place: LinkPlace) => LinkSpot | null
  show: (place: LinkPlace | null, scroll?: boolean) => void
  /** Show the next of a row's places, or the one before, and mark it. */
  step: (row: LinkRow, by: number) => void
  add: (row: LinkRow, place: LinkPlace) => boolean
  undo: (row: LinkRow) => boolean
  remove: (link: LinkInDraft) => void
  skip: (address: string, skipped: boolean) => void
  /** The words selected in the draft, where they can carry a link. */
  picked: Picked | null
  addPicked: (address: string) => boolean
  unpick: () => void
  /** Keeps the selected words marked in the draft while the writer is away from it. */
  markPicked: () => void
  find?: FindPages
  /** Look at the site again: its pages may have been read since. Null when it could not be loaded. */
  reload: () => Promise<LinksData | null>
  /** Whether there was anything to undo, or do again. */
  history: (back: boolean) => boolean
}

// --- the words being looked at ------------------------------------------------------------------

type Range = { from: number; to: number }
/** The words marked and, by the page each is for, where the place stepped to and the link put in from the panel are now. */
type Kept = { spot: DecorationSet; stepped: Record<string, Range>; added: Record<string, Range> }
const spotKey = new PluginKey<Kept>('linkSpot')
type Told = { spot?: Range | null; stepped?: Range & { address: string }; added?: Range & { address: string }; /** The page whose link was just taken out from its row. */ undone?: string }

/** Where these are after a change to the draft, without those whose words are gone. */
const moved = (kept: Record<string, Range>, by: Mapping) => Object.fromEntries(
  Object.entries(kept).map(([address, r]) => [address, { from: by.map(r.from, 1), to: by.map(r.to, -1) }] as const).filter(([, r]) => r.from < r.to),
)

/** Marks the words a link could go on while its row is being looked at. Part of the view, never of the draft. */
export const LinkSpotMark = Extension.create({
  name: 'linkSpot',
  addProseMirrorPlugins: () => [new Plugin<Kept>({
    key: spotKey,
    state: {
      init: () => ({ spot: DecorationSet.empty, stepped: {}, added: {} }),
      apply: (tr, was) => {
        const told = tr.getMeta(spotKey) as Told | undefined
        let { stepped, added } = was
        if (tr.docChanged) {
          stepped = moved(stepped, tr.mapping)
          added = moved(added, tr.mapping)
        }
        if (told?.undone) added = Object.fromEntries(Object.entries(added).filter(([address]) => address !== told.undone))
        if (told?.stepped) stepped = { ...stepped, [told.stepped.address]: { from: told.stepped.from, to: told.stepped.to } }
        if (told?.added) added = { ...added, [told.added.address]: { from: told.added.from, to: told.added.to } }
        const next = told?.spot
        if (next) return { stepped, added, spot: DecorationSet.create(tr.doc, [Decoration.inline(next.from, next.to, { class: 'found-current link-spot' })]) }
        // The writer has gone back to writing.
        if (next === null || (tr.selectionSet && !tr.docChanged)) return { stepped, added, spot: DecorationSet.empty }
        return { stepped, added, spot: was.spot.map(tr.mapping, tr.doc) }
      },
    },
    props: { decorations: (state) => spotKey.getState(state)?.spot },
  })],
})

const quietly = (tr: Transaction) => tr.setMeta('addToHistory', false).setMeta('skipTrailingNode', true)

function mark(editor: Editor, range: Range | null) {
  if (!range && spotKey.getState(editor.state)?.spot === DecorationSet.empty) return
  editor.view.dispatch(quietly(editor.state.tr.setMeta(spotKey, { spot: range } satisfies Told)))
}

// --- finding ------------------------------------------------------------------------------------

type Found = { /** The home of the site these are of. */ of?: string; doc: Node; texts: string[]; rows: LinkRow[]; inDraft: LinkInDraft[] }

const meets = (a: Range | null, b: Range) => a !== null && a.from < b.to && b.from < a.to

export function findLinks(doc: Node, data: LinksData, skipped: string[], host?: string, { stepped, added }: Pick<Kept, 'stepped' | 'added'> = { stepped: {}, added: {} }): Found {
  const json = doc.toJSON() as PMNode
  const { suggestions, closest } = suggestLinksFromDoc(data.targets, json, { dismissed: skipped, own: data.own })
  const targets = new Map(data.targets.map((t) => [t.address, t]))
  const inDraft = siteLinksIn(data.targets, json, [...data.own, ...(data.site ? [data.site.home] : []), ...(host ? [host] : [])]).map((l) => ({ address: l.address, page: l.target?.address ?? null, title: l.target?.title ?? null, place: l }))
  const rows = suggestions.map((s): LinkRow => {
    const about = { address: s.address, title: s.title, shared: s.shared.map((t) => t.term), competes: s.competes ?? false, at: 0, phrase: null, source: null, impressions: null, mine: false }
    if (s.state === 'linked') {
      // The one put in from here, where it is still there: the writer may have linked the page elsewhere too.
      const put = added[s.address]
      const mine = put && inDraft.find((l) => l.page === s.address && meets(rangeOf(doc, l.place), put))
      return { ...about, kind: 'none', state: 'linked', places: [mine ? mine.place : s.anchor], mine: Boolean(mine) }
    }
    if (s.state === 'dismissed') return { ...about, kind: 'none', state: 'skipped', places: [] }
    if (s.state === 'no_anchor') return { ...about, kind: 'none', state: 'open', places: [], phrase: s.phrase, source: s.source }
    const places = s.state === 'suggested' ? s.places : closest[s.termId]!
    const chosen = stepped[s.address]
    const kept = chosen ? places.findIndex((p) => meets(rangeOf(doc, p), chosen)) : -1
    const at = kept >= 0 ? kept : Math.max(places.findIndex((p) => p.block === s.anchor.block && p.from === s.anchor.from), 0)
    if (s.state === 'close') return { ...about, kind: 'check', state: 'open', places, at, phrase: s.term, source: s.source ?? null }
    const phrase = targets.get(s.address)?.phrases.find((p) => p.text === s.phrase)
    return { ...about, kind: 'good', state: 'open', places, at, phrase: s.phrase, source: s.source, impressions: phrase?.impressions ?? null }
  })
  return { of: data.site?.home, doc, texts: sourcedBlocksFromDoc(json).map((b) => b.text), rows, inDraft }
}

/** A place's words in the editor, from the text nodes the scorer says they sit in. */
function rangeOf(doc: Node, place: LinkPlace): Range | null {
  const first = place.pieces?.[0]
  const last = place.pieces?.at(-1)
  if (!first || !last) return null
  const a = startOf(doc, first.path)
  const b = startOf(doc, last.path)
  return a === null || b === null ? null : { from: a + first.from, to: b + last.to }
}

/** The same words in a draft that has changed since: those nearest to where they were. */
function again(places: LinkPlace[], was: LinkPlace): LinkPlace | undefined {
  const far = (p: LinkPlace) => Math.abs(p.block - was.block) * 1e6 + Math.abs(p.from - was.from)
  return places.filter((p) => p.text === was.text).sort((a, b) => far(a) - far(b))[0]
}

/** The words selected, when one link can go on them: in one paragraph, and not in code. A link they touch is taken whole, so none is ever cut in two. */
export function pickedIn({ selection, doc, schema }: EditorState): Picked | null {
  if (!(selection instanceof TextSelection) || selection.empty || !selection.$from.sameParent(selection.$to)) return null
  const link = schema.marks.link!
  const parent = selection.$from.parent
  if (!parent.type.allowsMarkType(link)) return null
  const chosen = doc.textBetween(selection.from, selection.to, undefined, '\ufffc')
  let from = selection.from + (chosen.length - chosen.trimStart().length)
  let to = selection.to - (chosen.length - chosen.trimEnd().length)
  if (from >= to) return null
  const start = selection.$from.start()
  const runs: (Range & { href: string })[] = []
  let code = false
  parent.forEach((node, offset) => {
    const at = { from: start + offset, to: start + offset + node.nodeSize }
    if (at.from < to && at.to > from && node.marks.some((m) => m.type !== link && m.type.excludes(link))) code = true
    const href = link.isInSet(node.marks)?.attrs.href as string | undefined
    const last = runs.at(-1)
    if (href === undefined) return
    if (last && last.to === at.from && last.href === href) last.to = at.to
    else runs.push({ ...at, href })
  })
  if (code) return null
  const touched = runs.filter((r) => r.from < to && r.to > from)
  from = Math.min(from, ...touched.map((r) => r.from))
  to = Math.max(to, ...touched.map((r) => r.to))
  const [only] = touched
  const href = only && only.from === from && only.to === to ? only.href : null
  const text = doc.textBetween(from, to, undefined, ' ').trim()
  return text ? { from, to, text, href, replaces: touched.map((r) => r.href) } : null
}

const FIND_AFTER = 250
// Selecting stops and starts more than typing does, and each look-up counts toward a share link's limit.
const PICKED_AFTER = 400
/** As much as is looked for. The server takes 1,000. */
const LONGEST = 300
const LONGEST_PICKED = 1000

/** Pages found for what was typed, a moment after typing stops. Null until there is an answer for it. With `any`, for words that were selected. */
export function useFound(find: FindPages | undefined, typed: string, any = false): { found: FoundPages | null; failed: boolean } {
  // By whole characters: half an emoji can't be sent.
  const words = Array.from(typed.trim()).slice(0, any ? LONGEST_PICKED : LONGEST).join('')
  const [answer, setAnswer] = useState<{ words: string; any: boolean; found: FoundPages | null } | null>(null)
  useEffect(() => {
    if (!find || !words) return
    let live = true
    const timer = window.setTimeout(() => {
      find(words, any).then((found) => live && setAnswer({ words, any, found }), () => live && setAnswer({ words, any, found: null }))
    }, any ? PICKED_AFTER : FIND_AFTER)
    return () => { live = false; window.clearTimeout(timer) }
  }, [find, words, any])
  const mine = answer?.words === words && answer.any === any && words !== '' ? answer : null
  return { found: mine?.found ?? null, failed: mine !== null && mine.found === null }
}

const withSkipped = (now: string[], [address]: string[], skipped: boolean) => [...now.filter((a) => a !== address), ...(skipped ? [address!] : [])]

const BEFORE = 80

// Typing never waits for this: the draft is looked at again once it pauses.
const LOOK_AGAIN_AFTER = 200

/** `doc` is the draft as the screen has it, so a change to it is seen. The server is asked again when `afresh` changes. */
export function useLinks(editor: Editor | null, source: LinksSource | undefined, doc: JSONContent, canEdit: boolean, afresh: unknown, host?: string, choice?: SiteChoice) {
  // Skips made so far. An answer asked for before the latest knows nothing of it.
  const made = useRef(0)
  const saving = useRef(0)
  const got = useRef<LinksData | null>(null)
  const { data: loaded, error, reload: loadAgain } = useLoad(async () => {
    // Nor does one asked for while an earlier skip is still being saved.
    const skips = saving.current ? null : made.current
    return source ? { data: (got.current = await source.load()), skips, source } : null
  }, [source, afresh])
  const reload = useCallback(async () => ((await loadAgain()) ? got.current : null), [loadAgain])
  // What came for the site the brief had before says nothing of the one it has now.
  const changing = Boolean(loaded && source && loaded.source !== source)
  const data = changing ? null : (loaded?.data ?? null)
  const send = useMemo(() => {
    const skip = source?.skip
    return skip && canEdit ? async ([address]: string[], skipped: boolean) => {
      try {
        return (await skip(address!, skipped)).skipped
      } finally {
        saving.current--
      }
    } : undefined
  }, [source, canEdit])
  const skips = useSaid<string[], boolean>([], send, withSkipped, 'That was not saved. Try again.')
  const { said: skipped, reset } = skips
  useEffect(() => { if (loaded && loaded.skips === made.current) reset(loaded.data.skipped) }, [loaded, reset])

  const [last, setFound] = useState<Found | null>(null)
  const latest = useRef<Found | null>(null)
  const ready = data?.state === 'ready' ? data : null
  const found = ready && last?.of === ready.site?.home ? last : null
  const look = useCallback(() => {
    if (!ready || !editor || editor.isDestroyed) return null
    const next = findLinks(editor.state.doc, ready, skipped, host, spotKey.getState(editor.state))
    latest.current = next
    setFound(next)
    return next
  }, [ready, editor, skipped, host])
  // At once for new pages or a skip, and after a pause for typing.
  useEffect(() => { look() }, [look])
  useEffect(() => {
    if (!latest.current || latest.current.doc === editor?.state.doc) return
    const timer = window.setTimeout(look, LOOK_AGAIN_AFTER)
    return () => window.clearTimeout(timer)
  }, [doc, editor, look])

  const [added, setAdded] = useState<Record<string, LinkKind>>({})

  const view = useRef<LinksPlace>({ tab: 'suggested', shown: { good: 10, check: 10, none: 10 }, from: null })

  /** What was found in the draft as it is this moment: a press can come before the pause after typing is over. */
  const now = useCallback(() => (latest.current && latest.current.doc === editor?.state.doc ? latest.current : look()), [editor, look])

  const spot = useCallback((place: LinkPlace): LinkSpot | null => {
    const range = found && rangeOf(found.doc, place)
    if (!range) return null
    const text = found.texts[place.block]!
    const sentence = sentenceAt(text, place)
    // The last place the sentence starts at or before the words is the one they are in.
    const start = Math.max(text.lastIndexOf(sentence, place.from), 0)
    const before = text.slice(start, place.from)
    // Three lines are shown, so a long way into a sentence is cut to keep the words in sight.
    const near = before.length > BEFORE ? `… ${before.slice(-BEFORE).replace(/^\S*\s/, '')}` : before
    return { ...range, text: place.text, before: near, after: text.slice(place.to, Math.min(start + sentence.length, place.to + 400)) }
  }, [found])

  const show = useCallback((place: LinkPlace | null, scroll = false) => {
    if (!editor || editor.isDestroyed) return
    if (!place) return mark(editor, null)
    const at = now()
    const same = at && (at === found ? place : again([...at.rows.flatMap((r) => r.places), ...at.inDraft.map((l) => l.place)], place))
    const range = same && rangeOf(at.doc, same)
    mark(editor, range || null)
    if (range && scroll) editor.view.dom.querySelector('.link-spot')?.scrollIntoView({ block: 'center' })
  }, [editor, found, now])

  const step = useCallback((row: LinkRow, by: number) => {
    if (!editor || editor.isDestroyed) return
    // Before the next look, the draft can be newer than the places on screen.
    const at = now()
    const mine = at?.rows.find((r) => r.address === row.address)
    const place = mine?.places[(mine.at + by + mine.places.length) % mine.places.length]
    const range = at && place && rangeOf(at.doc, place)
    if (!range) return
    editor.view.dispatch(quietly(editor.state.tr.setMeta(spotKey, { spot: range, stepped: { ...range, address: row.address } } satisfies Told)))
    look()
  }, [editor, now, look])

  /** `page` is the page a link is put in for from here or, with no `href`, whose link from here is taken out. `not` is one a link is put in for that was not from here. */
  const change = useCallback((range: Range | Range[] | null | undefined, href: string | null, page?: string, not?: string) => {
    const ranges = Array.isArray(range) ? range : range ? [range] : []
    if (!editor || editor.isDestroyed || !editor.isEditable || !ranges.length) return false
    const link = editor.schema.marks.link!
    // A step of its own to undo, however soon after typing.
    const tr = closeHistory(editor.state.tr)
    for (const { from, to } of ranges) {
      if (href === null) tr.removeMark(from, to, link)
      else tr.addMark(from, to, link.create({ href }))
    }
    editor.view.dispatch(tr.setMeta(spotKey, { spot: null, ...(page ? (href === null ? { undone: page } : { added: { ...ranges[0]!, address: page } }) : { undone: not }) } satisfies Told))
    look()
    return true
  }, [editor, look])

  const add = useCallback((row: LinkRow, place: LinkPlace) => {
    const at = now()
    const mine = at?.rows.find((r) => r.address === row.address)
    // The same words in another sentence were not what was read.
    const read = (from: Found | null, p: LinkPlace) => from && sentenceAt(from.texts[p.block]!, p)
    const same = !at || mine?.state !== 'open' ? undefined
      : at === found ? place : [mine.places[mine.at], again(mine.places, place)].find((p) => p?.text === place.text && read(at, p) === read(found, place))
    if (!at || !same) return false
    if (!change(rangeOf(at.doc, same), row.address, row.address)) return false
    setAdded((was) => ({ ...was, [row.address]: row.kind }))
    return true
  }, [now, found, change])

  const unlink = useCallback((row: LinkRow) => {
    const at = now()
    const mine = at?.rows.find((r) => r.address === row.address)
    const put = editor && spotKey.getState(editor.state)?.added[row.address]
    if (!at || !put || mine?.state !== 'linked') return false
    // Each part of it that still leads to the page, where its words were split over two paragraphs or some linked elsewhere since.
    const parts = at.inDraft.filter((l) => l.page === row.address).map((l) => rangeOf(at.doc, l.place)).filter((r): r is Range => r !== null && meets(r, put))
    return change(parts, null, row.address)
  }, [editor, now, change])

  const remove = useCallback((link: LinkInDraft) => {
    const at = now()
    const same = at && (at === found ? link.place : again(at.inDraft.filter((l) => l.address === link.address).map((l) => l.place), link.place))
    if (at && same) change(rangeOf(at.doc, same), null)
  }, [now, found, change])

  const picked = useEditorState({
    editor,
    selector: ({ editor: e }) => (canEdit && e ? pickedIn(e.state) : null),
    equalityFn: (a, b) => JSON.stringify(a) === JSON.stringify(b),
  }) ?? null
  const clearSelection = useCallback((at: number) => {
    if (editor && !editor.isDestroyed) editor.view.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, at)))
  }, [editor])
  const addPicked = useCallback((address: string) => {
    const chosen = editor && !editor.isDestroyed ? pickedIn(editor.state) : null
    const row = now()?.rows.find((r) => r.address === address)
    const listed = row?.state === 'open'
    // Undo on its row takes a link out. It can't put back one that was there before, so it is not offered for these.
    const fresh = listed && !chosen?.replaces.length
    const put = editor && spotKey.getState(editor.state)?.added[address]
    // Nor for one put in here before, where the writer has linked those words themselves since.
    const lost = chosen?.replaces.length && put && meets(put, chosen) ? address : undefined
    if (!chosen || !change(chosen, address, fresh ? address : undefined, lost)) return false
    if (listed) setAdded((was) => ({ ...was, [address]: row.kind }))
    clearSelection(chosen.to)
    return true
  }, [editor, now, change, clearSelection])
  const unpick = useCallback(() => { if (editor) clearSelection(editor.state.selection.to) }, [editor, clearSelection])
  const markPicked = useCallback(() => {
    const chosen = editor && !editor.isDestroyed ? pickedIn(editor.state) : null
    if (editor && chosen) mark(editor, chosen)
  }, [editor])

  const say = skips.say
  const skip = useCallback((address: string, on: boolean) => { if (!say) return; made.current++; saving.current++; say([address], on) }, [say])
  const history = useCallback((back: boolean) => {
    if (!editor?.isEditable) return false
    const done = (back ? undo : redo)(editor.state, editor.view.dispatch)
    look()
    return done
  }, [editor, look])

  // No button for a brief still being built, or one with no site for someone who can't choose it. A failure keeps what was there.
  const has = data ? data.state === 'unread' || data.state === 'ready' || (data.state === 'no_site' && Boolean(choice?.sites.length)) : changing || Boolean(source && error)
  const control: LinksControl | undefined = has ? {
    data, failed: data ? '' : (error?.message ?? ''), error: skips.error, rows: found?.rows ?? [], inDraft: found?.inDraft ?? [], added, canEdit, linkers: source?.linkers,
    pagesAt: data?.site?.id ? source?.pagesAt?.(data.site.id) : undefined, choice, view,
    spot, show, step, add, undo: unlink, remove, skip, reload, history,
    picked, addPicked, unpick, markPicked, find: canEdit ? source?.find : undefined,
  } : undefined
  return { control, saver: skips.saver }
}

/** One line for the button's tooltip. */
export function linksSummary({ data, failed, rows, inDraft }: Pick<LinksControl, 'data' | 'failed' | 'rows' | 'inDraft'>): string {
  if (failed) return 'Could not be loaded'
  if (!data) return 'Loading'
  if (data.state === 'no_site') return 'No site chosen'
  if (data.state !== 'ready') return 'Pages not read yet'
  const toAdd = rows.filter((r) => r.state === 'open' && r.places.length).length
  return `${toAdd} to add · ${inDraft.length} in the draft`
}
