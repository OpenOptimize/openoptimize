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
    // The same listed page twice is one repeat: one row is ticked.
    expect(readAddresses('https://b.example https://b.example/#top', listed).repeats).toEqual(['https://b.example/'])
    expect(pageKey('https://a.example/x?p=1')).not.toBe(pageKey('https://a.example/x'))
  })

  it('refuses what cannot be a public web page', () => {
    const wrong = ['ftp://a.example/', 'https://me:pw@a.example/', 'https://a.example:8443/', 'http://localhost/', 'words', 'file:///etc/passwd']
    expect(readAddresses(wrong.join('\n'), [])).toEqual({ added: [], repeats: [], wrong })
  })

  it('refuses what the server refuses on sight, by name or number', () => {
    const wrong = ['http://printer.local/', 'http://db.internal/', 'http://nas.home.arpa/', 'http://app.localhost/', 'http://127.0.0.1/', 'http://10.1.2.3/', 'http://172.20.0.1/', 'http://192.168.1.1/', 'http://169.254.169.254/', 'http://100.64.0.1/', 'http://[::1]/', 'http://[fd00::1]/', 'http://[fe80::1]/', 'http://[::ffff:10.0.0.1]/']
    expect(readAddresses(wrong.join('\n'), [])).toEqual({ added: [], repeats: [], wrong })
  })

  it('takes public addresses written as numbers, and the standard ports', () => {
    const right = ['https://[2606:4700:4700::1111]/a', 'http://93.184.216.34/', 'http://172.32.0.1/', 'http://a.example:443/', 'https://local.example/']
    expect(readAddresses(right.join('\n'), [])).toEqual({ added: right, repeats: [], wrong: [] })
  })
})
