import { describe, expect, it } from 'vitest'
import { pairsOf } from '../src/lib/moves'

describe('a pasted list of moves', () => {
  it('takes tabs, spaces and commas, and leaves an address’s own commas alone', () => {
    const text = '/a\t/b\nhttps://example.com/x,y, https://example.com/z\n\n"/c","/d"\r\n/e   /f'
    expect(pairsOf(text)).toEqual({
      pairs: [{ old: '/a', new: '/b' }, { old: 'https://example.com/x,y', new: 'https://example.com/z' }, { old: '/c', new: '/d' }, { old: '/e', new: '/f' }],
      wrong: [],
    })
  })
  it('leaves out the status a list of redirects has in its own column', () => {
    const pairs = [{ old: '/a', new: '/b' }]
    for (const line of ['/a,301,/b', '/a 302 /b', '"/a","301","/b"', '/a;/b;301', '/a\t/b\t308']) expect(pairsOf(line), line).toEqual({ pairs, wrong: [] })
    expect(pairsOf('/top-301 /b,4')).toEqual({ pairs: [{ old: '/top-301', new: '/b,4' }], wrong: [] })
  })
  it('says which lines aren’t a pair', () => {
    expect(pairsOf('/a /b\nOld New\n/c\n/d /e /f')).toEqual({ pairs: [{ old: '/a', new: '/b' }], wrong: [2, 3, 4] })
  })
})
