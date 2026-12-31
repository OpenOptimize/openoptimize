import type { JSONContent } from '@tiptap/react'
import type { DraftBody, PropertiesBody } from './types'

/**
 * Writing a tab could not save: the connection dropped, someone else saved first, or the session
 * moved to a different workspace. It is kept in this browser, for this person (or share link) and
 * brief, with the revision each part was written over, and offered back when the brief is opened
 * again. Each time the brief is opened keeps its own, so one that saves never clears another's.
 */
export type KeptWriting = {
  draft?: DraftBody
  draftRevision?: number
  writer?: JSONContent
  writerRevision?: number
  at: number
}
/** One copy, and what to forget it by. */
export type KeptCopy = KeptWriting & { id: string }

// Kept a week: long enough to come back to, not so long that an old copy surprises anyone.
const KEPT_FOR = 7 * 24 * 60 * 60 * 1000
const PREFIX = 'openoptimize:unsaved:'
const under = (who: string, briefId: string) => `${PREFIX}${who}:${briefId}`

/** Who a share link's writing is kept for: enough of the link to tell it from another, never all of it. */
export const linkKeeper = (token: string) => ({ userId: 'link', briefId: token.slice(0, 12) })

/** Where one opening of a brief keeps its writing. */
export type Keeper = { userId: string; briefId: string; opening: string }
export const newOpening = () => Math.random().toString(36).slice(2)
const placeOf = (keeper: Keeper) => `${under(keeper.userId, keeper.briefId)}:${keeper.opening}`

/** False when the browser has no room, or keeps nothing. */
export function keepWriting(keeper: Keeper, kept: Omit<KeptWriting, 'at'>): boolean {
  try {
    localStorage.setItem(placeOf(keeper), JSON.stringify({ ...kept, at: Date.now() }))
    return true
  } catch {
    return false
  }
}

/** The newest copy kept for this brief, whichever tab kept it. */
export function keptWriting(who: string, briefId: string): KeptCopy | null {
  try {
    const start = under(who, briefId)
    const found: KeptCopy[] = []
    for (const id of Object.keys(localStorage)) {
      // The bare key is from before each tab kept its own.
      if (id !== start && !id.startsWith(`${start}:`)) continue
      const kept = readCopy(id)
      if (!kept || (!kept.draft && !kept.writer) || Date.now() - kept.at > KEPT_FOR) forgetWriting(id)
      else found.push({ ...kept, id })
    }
    return found.sort((a, b) => b.at - a.at)[0] ?? null
  } catch {
    return null
  }
}

function readCopy(id: string): KeptWriting | null {
  try {
    return JSON.parse(localStorage.getItem(id) ?? 'null') as KeptWriting | null
  } catch {
    return null
  }
}

export function forgetWriting(id: string): void {
  try {
    localStorage.removeItem(id)
  } catch {
    // Nothing to forget.
  }
}

/** What this opening kept is saved, so only its own copy goes. */
export const forgetOwn = (keeper: Keeper) => forgetWriting(placeOf(keeper))

/** Signing out leaves nothing of anyone's writing for the next person on this browser. */
export function forgetAllWriting(): void {
  try {
    Object.keys(localStorage).filter((k) => k.startsWith(PREFIX)).forEach((k) => localStorage.removeItem(k))
  } catch {
    // Nothing to forget.
  }
}

/** The kept writing as plain text, one block a line, to copy when it can't be put back. */
export function keptText(kept: KeptWriting): string {
  const text = (node: JSONContent): string =>
    node.type === 'text' ? node.text ?? '' : node.type === 'hardBreak' ? '\n' : (node.content ?? []).map(text).join(node.type === 'doc' || node.type?.endsWith('List') || node.type === 'listItem' ? '\n' : '')
  const parts: string[] = []
  if (kept.draft) {
    if (kept.draft.seo_title) parts.push(kept.draft.seo_title)
    if (kept.draft.description) parts.push(kept.draft.description)
    if (kept.draft.slug) parts.push(`/${kept.draft.slug}`)
    if (kept.draft.properties?.excerpt) parts.push(kept.draft.properties.excerpt)
    if (kept.draft.properties?.featured.alt) parts.push(kept.draft.properties.featured.alt)
    // Kept by the version before, it has none.
    const social = kept.draft.properties?.social as Partial<PropertiesBody['social']> | undefined
    if (social?.title) parts.push(social.title)
    if (social?.description) parts.push(social.description)
    parts.push(text(kept.draft.doc))
  }
  if (kept.writer) parts.push(text(kept.writer))
  return parts.join('\n\n')
}

/** The same, ready for `copyRich`. */
export const asLines = (text: string) => text.split('\n').map((line) => `<p>${line.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</p>`).join('')
