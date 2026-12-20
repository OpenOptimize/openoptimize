import type { JSONContent } from '@tiptap/react'
import type { DraftBody } from './types'

/**
 * Writing a tab could not save because another tab moved the session to a different workspace.
 * It is kept in this browser, by brief, and offered back when the brief is opened again.
 */
export type KeptWriting = { draft?: DraftBody; writer?: JSONContent; at: number }

// Kept a week: long enough to come back to, not so long that an old copy surprises anyone.
const KEPT_FOR = 7 * 24 * 60 * 60 * 1000
const key = (briefId: string) => `openoptimize:unsaved:${briefId}`

export function keepWriting(briefId: string, kept: Omit<KeptWriting, 'at'>): void {
  try {
    localStorage.setItem(key(briefId), JSON.stringify({ ...kept, at: Date.now() }))
  } catch {
    // Storage full or switched off: nothing more can be done from a tab that has stopped.
  }
}

export function keptWriting(briefId: string): KeptWriting | null {
  try {
    const raw = localStorage.getItem(key(briefId))
    const kept = raw ? (JSON.parse(raw) as KeptWriting) : null
    if (!kept || (!kept.draft && !kept.writer) || Date.now() - kept.at > KEPT_FOR) {
      forgetWriting(briefId)
      return null
    }
    return kept
  } catch {
    return null
  }
}

export function forgetWriting(briefId: string): void {
  try {
    localStorage.removeItem(key(briefId))
  } catch {
    // Nothing to forget.
  }
}
