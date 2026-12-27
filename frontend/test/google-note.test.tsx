import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { PagesPanel } from '../src/components/Pages'
import { googleNote } from '../src/lib/google'
import * as session from '../src/lib/session'

const page = (rank: number): Brief['competitors'][number] => ({
  rank, url: `https://site${rank}.example/a`, domain: `site${rank}.example`, title: `Page ${rank}`, words: 900, subheadings: 2, excluded: null, score: 60,
})
const brief = (google?: unknown, language = 'en') =>
  ({ keyword: 'rye', locale: { country: 'AU', language, device: 'desktop' }, competitors: [page(1), page(2), page(3)], ...(google ? { google } : {}) }) as unknown as Brief
const signedIn = (language_ready: boolean) =>
  vi.spyOn(session, 'useSignedIn').mockReturnValue({ meta: { language_ready } } as ReturnType<typeof session.useSignedIn>)
const panel = (b: Brief) => renderToStaticMarkup(<PagesPanel brief={b} error="" rebuild={async () => {}} />)
const disabled = (html: string) => /<button[^>]*disabled=""[^>]*>Rebuild brief/.test(html)

afterEach(() => vi.restoreAllMocks())

describe('googleNote', () => {
  it('says a rebuild can change the score when the key was added or removed since', () => {
    expect(googleNote(brief(), true)?.text).toMatch(/can add terms, so your draft's score can change/)
    expect(googleNote(brief({ entities: [] }), false)?.text).toMatch(/leaves them out, so your draft's score can change/)
  })

  it('says why Google gave nothing, and to try again', () => {
    const note = googleNote(brief({ error: 'Google refused the key' }), true)
    expect(note).toMatchObject({ failed: true })
    expect(note?.text).toMatch(/Google refused the key\. Rebuild to try again/)
  })

  it('says to wait a day when the server will not ask again before then', () => {
    expect(googleNote(brief({ error: "Google's reply could not be used" }), true)?.text).toMatch(/Rebuild after a day/)
  })

  it('says nothing when a rebuild would read the same words, or when it is not known', () => {
    expect(googleNote(brief({ entities: [] }), true)).toBeNull()
    expect(googleNote(brief(), false)).toBeNull()
    expect(googleNote(brief({ error: 'Google refused the key' }), false)).toBeNull()
    expect(googleNote(brief(), null)).toBeNull()
    expect(googleNote(brief(undefined, 'fr'), true)).toBeNull()
  })
})

describe('PagesPanel with Google language data', () => {
  it('can rebuild the same pages when that would bring Google words in', () => {
    signedIn(true)
    const html = panel(brief())
    expect(html).toContain('Rebuilding can add terms')
    expect(disabled(html)).toBe(false)
  })

  it('says nothing of Google when there is no key', () => {
    signedIn(false)
    const html = panel(brief())
    expect(html).not.toContain('Google')
    expect(disabled(html)).toBe(false)
  })
})
