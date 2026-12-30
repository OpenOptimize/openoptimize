import type { JSONContent } from '@tiptap/react'
import type { DraftBody, PropertiesBody } from './types'

/**
 * Writing a tab could not save because the session moved to a different workspace. It is kept
 * in this browser, for this person and brief, with the revision each part was written over, and
 * offered back when the brief is opened again. Two stopped tabs on one brief keep the later one.
 */
export type KeptWriting = {
  draft?: DraftBody
  draftRevision?: number
  writer?: JSONContent
  writerRevision?: number
  at: number
}

// Kept a week: long enough to come back to, not so long that an old copy surprises anyone.
const KEPT_FOR = 7 * 24 * 60 * 60 * 1000
const PREFIX = 'openoptimize:unsaved:'
const key = (userId: string, briefId: string) => `${PREFIX}${userId}:${briefId}`

export function keepWriting(userId: string, briefId: string, kept: Omit<KeptWriting, 'at'>): void {
  try {
    localStorage.setItem(key(userId, briefId), JSON.stringify({ ...kept, at: Date.now() }))
  } catch {
    // Storage full or switched off: nothing more can be done from a tab that has stopped.
  }
}

export function keptWriting(userId: string, briefId: string): KeptWriting | null {
  try {
    const raw = localStorage.getItem(key(userId, briefId))
    const kept = raw ? (JSON.parse(raw) as KeptWriting) : null
    if (!kept || (!kept.draft && !kept.writer) || Date.now() - kept.at > KEPT_FOR) {
      forgetWriting(userId, briefId)
      return null
    }
    return kept
  } catch {
    return null
  }
}

export function forgetWriting(userId: string, briefId: string): void {
  try {
    localStorage.removeItem(key(userId, briefId))
  } catch {
    // Nothing to forget.
  }
}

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
