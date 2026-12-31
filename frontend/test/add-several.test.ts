import { describe, expect, it } from 'vitest'
import { bodyOf, clashes, rowOf, sitesOf, type NewRow } from '@/lib/add-several'
import type { Site } from '@/lib/types'

const row = (site_url: string, home: string, more: Partial<NewRow> = {}): NewRow => ({ ...rowOf({ level: 'workspace', site_url, readable: true, sites: [] }), state: 'ready', about: { home, name: 'A', country: 'AU', folders: [] }, name: 'A', country: 'AU', ...more })
const domain = row('sc-domain:a.example', 'https://www.a.example/')
const address = row('https://a.example/', 'https://a.example/')
const found = (rows: NewRow[], sites: Pick<Site, 'home' | 'name'>[] = []) => Object.fromEntries(clashes(rows, sites as Site[]))

describe('the same website twice', () => {
  it('leaves out the second', () => expect(found([domain, address])).toEqual({ 'https://a.example/': 'a.example' }))
  it('brings it in when the first is left out', () => expect(found([{ ...domain, on: false }, address])).toEqual({}))
  it('still leaves it out once the other is added, in any order', () => {
    expect(found([{ ...domain, state: 'added' }, address])).toEqual({ 'https://a.example/': 'a.example' })
    expect(found([domain, { ...address, state: 'added' }])).toEqual({ 'sc-domain:a.example': 'a.example' })
  })
  it('leaves out one there is a site for', () => expect(found([address], [{ home: 'https://www.a.example', name: 'Mine' }])).toEqual({ 'https://a.example/': 'Mine' }))
  it('counts each country folder as an address', () => {
    const folders = ['au', 'nz'].map((f) => ({ home: `https://a.example/${f}/`, name: f, country: 'AU' }))
    const split = { ...domain, split: true, about: { ...domain.about!, folders } }
    const au = row('https://a.example/au/', 'https://a.example/au/')
    expect(found([split, au])).toEqual({ 'https://a.example/au/': 'a.example' })
    expect(found([au, split])).toEqual({ 'sc-domain:a.example': 'a.example/au' })
    expect(found([split], [{ home: 'https://a.example/nz', name: 'Mine' }])).toEqual({ 'sc-domain:a.example': 'Mine' })
    expect(found([{ ...split, split: false }, au])).toEqual({})
  })
  it('tells folders apart', () => expect(found([address, row('https://a.example/nz/', 'https://a.example/nz/')])).toEqual({}))
})

it('sends one site, or one for each country folder', () => {
  const folders = [{ home: 'https://a.example/au/', name: 'A AU', country: 'AU' }]
  const split = { ...domain, about: { ...domain.about!, folders } }
  expect(sitesOf(split)).toEqual([{ name: 'A', home: 'https://www.a.example/', country: 'AU' }])
  expect(bodyOf({ ...split, split: true }, false)).toEqual({ sites: folders, property: { level: 'workspace', site_url: 'sc-domain:a.example' }, import_figures: false })
})
