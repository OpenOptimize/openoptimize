import { describe, expect, it } from 'vitest'
import { formatPage, formatReport } from '../src/siteLinks.ts'

describe('internal link answers', () => {
  it('leaves an unknown figure out and says how much was read', () => {
    const text = formatReport({
      show: 'deep', total: 1, page: 1, pages_read: 2, pages_listed: 3, notes: [],
      columns: [{ key: 'depth', label: 'Clicks from home', help: '' }, { key: 'in_text', label: 'Links in text', help: '' }],
      rows: [{ page_id: 'p', address: 'https://example.com/a', title: 'A', values: { depth: null, in_text: 0 }, why: 'No path found.' }],
    })
    expect(text).toContain('2 of 3 pages')
    expect(text).toContain('Links in text: 0')
    expect(text).not.toContain('Clicks from home')
  })

  it('says a page not read has links that are not known', () => {
    const text = formatPage({ into: [], out: null, read: 0, listed: 3 }, { state: 'no_words', matches: [], read: 0, listed: 3 })
    expect(text).toContain('not known until it is read')
    expect(text).toContain('Links to this page: not known')
    expect(formatPage({ into: [], out: [], read: 3, listed: 3 }, { state: 'not_listed', matches: [], read: 3, listed: 3 })).toContain('as it stands')
  })
})
