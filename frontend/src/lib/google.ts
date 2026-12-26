import type { Brief } from '@openoptimize/scorer'
import { useSignedIn } from './session'

/** What a brief keeps of Google's language data (decision 0078): the words, or why there are none. */
export type GoogleWords = { error?: string; entities?: unknown[] }

const wordsOf = (brief: Brief): GoogleWords | undefined => (brief as Brief & { google?: GoogleWords }).google

/** Paid for, so the server waits a day before it asks for that page again. */
const HELD = ["Google's reply could not be used", 'A reply saved from Google could not be read']

export type GoogleNote = { failed: boolean; text: string }

/**
 * What to say before a rebuild, when Google's words would come into the brief or drop out of it.
 * `ready` is whether the server has a key; null when that is not known, and then nothing is said.
 */
export function googleNote(brief: Brief, ready: boolean | null): GoogleNote | null {
  const google = wordsOf(brief)
  if (ready === null || brief.locale?.language !== 'en') return null
  if (ready && google?.error) {
    return { failed: true, text: `This brief was built without Google's language data. ${google.error}. ${HELD.includes(google.error) ? 'Rebuild after a day to try again.' : 'Rebuild to try again.'} If it works, your draft's score can change.` }
  }
  if (ready && !google) {
    return { failed: false, text: "Google language data was turned on after this brief was built. Rebuilding can add terms, so your draft's score can change." }
  }
  if (!ready && google?.entities) {
    return { failed: false, text: "This brief has terms from Google's language data, which is now off. Rebuilding leaves them out, so your draft's score can change." }
  }
  return null
}

export function useGoogleNote(brief: Brief): GoogleNote | null {
  return googleNote(brief, useSignedIn()?.meta?.language_ready ?? null)
}
