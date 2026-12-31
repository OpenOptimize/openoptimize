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
  it('says which lines aren’t a pair', () => {
    expect(pairsOf('/a /b\nOld New\n/c\n/d /e /f')).toEqual({ pairs: [{ old: '/a', new: '/b' }], wrong: [2, 3, 4] })
  })
})
