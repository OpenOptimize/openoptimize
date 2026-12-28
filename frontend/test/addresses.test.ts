import { describe, expect, it } from 'vitest'
import { pageKey, readAddresses } from '../src/lib/addresses'

describe('readAddresses', () => {
  it('takes one or more addresses, by line, space or comma, and adds https', () => {
    expect(readAddresses(' https://a.example/x#top\nb.example/y, http://c.example ', [])).toEqual({
      added: ['https://a.example/x', 'https://b.example/y', 'http://c.example/'], repeats: [], wrong: [],
    })
  })

  it('finds a listed page however its address is written, and adds nothing twice', () => {
    const listed = ['https://www.a.example/x/', 'https://b.example/']
    expect(readAddresses('http://a.example/x https://new.example/ new.example', listed)).toEqual({
      added: ['https://new.example/'], repeats: ['https://www.a.example/x/'], wrong: [],
    })
    expect(pageKey('https://a.example/x?p=1')).not.toBe(pageKey('https://a.example/x'))
  })

  it('refuses what cannot be a public web page', () => {
    const wrong = ['ftp://a.example/', 'https://me:pw@a.example/', 'https://a.example:8443/', 'http://localhost/', 'words', 'file:///etc/passwd']
    expect(readAddresses(wrong.join('\n'), [])).toEqual({ added: [], repeats: [], wrong })
  })
})
