import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { SiteIcon } from '../src/components/SiteIcon'
import { hostOf, siteLetters } from '../src/lib/site-icons'

describe('the host an icon is kept under', () => {
  it('is the same however the site is written', () => {
    for (const site of ['example.com', 'www.example.com', 'https://WWW.Example.com:8443/a?b#c', 'http://example.com']) expect(hostOf(site)).toBe('example.com')
    expect(hostOf('https://bücher.example/')).toBe('xn--bcher-kva.example')
    expect(hostOf('')).toBe('')
    expect(hostOf('not a site')).toBe('')
  })
})

describe('the letters of a site with no icon', () => {
  it('come from the name it was registered under', () => {
    const letters = { 'https://en.wikipedia.org/wiki/Gutter': 'WI', 'www.example.com.au': 'EX', 'https://blog.shop.co.uk/': 'SH', 'com.au': 'CO', 'x.org': 'X', 'a-b.example.net': 'EX', '3m.com': '3M', 'a-b.net': 'AB' }
    for (const [site, two] of Object.entries(letters)) expect(siteLetters(site)).toBe(two)
  })
  it('are nothing, not an error, for what is not a site', () => {
    expect(siteLetters('')).toBe('')
    expect(siteLetters('not a site')).toBe('')
  })
  it('are hidden from screen readers and load nothing', () => {
    const html = renderToStaticMarkup(<SiteIcon site="https://example.com/" />)
    expect(html).toContain('aria-hidden="true"')
    expect(html).toContain('>EX<')
    expect(html).not.toContain('<img')
  })
})
