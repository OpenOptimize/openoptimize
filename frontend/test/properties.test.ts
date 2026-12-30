import { describe, expect, it } from 'vitest'
import { anySet, socialImageOf, choices, draftImages, featuredOf, NO_PROPERTIES, propertiesBody, propertiesOf } from '../src/lib/properties'
import { keptAddresses } from '../src/lib/image-address'

const ONE = '11111111-1111-4111-8111-111111111111'
const TWO = '22222222-2222-4222-8222-222222222222'
const pic = (src: string, alt = '', title = '') => ({ type: 'image', attrs: { src, alt, title } })
const doc = (...content: object[]) => ({ type: 'doc', content })

const BLANK = { title: '', description: '', image: { mode: 'featured' } }

describe('page properties', () => {
  it('start empty, with the first image of the draft', () => {
    expect(propertiesOf(undefined)).toEqual(NO_PROPERTIES)
    expect(NO_PROPERTIES).toEqual({ excerpt: '', mode: 'first', image: null, alt: '', socialTitle: '', socialDescription: '', socialImage: null })
  })

  it('are read from what the server saved, keeping the image only with chosen', () => {
    const saved = { excerpt: 'Hi', featured: { mode: 'chosen' as const, image: ONE, alt: 'A', resolved: null }, social: { title: 'S', description: 'D', image: { mode: 'chosen' as const, image: TWO, resolved: null } } }
    expect(propertiesOf(saved)).toEqual({ excerpt: 'Hi', mode: 'chosen', image: ONE, alt: 'A', socialTitle: 'S', socialDescription: 'D', socialImage: TWO })
    expect(propertiesOf({ ...saved, social: { ...saved.social, image: { mode: 'featured', image: TWO, resolved: null } } }).socialImage).toBeNull()
    expect(propertiesOf({ ...saved, featured: { ...saved.featured, mode: 'none', image: ONE } }).image).toBeNull()
  })

  it('are sent with the image only for chosen', () => {
    expect(propertiesBody({ ...NO_PROPERTIES, excerpt: 'x', mode: 'first', image: ONE, alt: '' })).toEqual({ excerpt: 'x', featured: { mode: 'first', alt: '' }, social: BLANK })
    expect(propertiesBody({ ...NO_PROPERTIES, excerpt: '', mode: 'chosen', image: ONE, alt: 'a' })).toEqual({ excerpt: '', featured: { mode: 'chosen', image: ONE, alt: 'a' }, social: BLANK })
    const own = propertiesBody({ ...NO_PROPERTIES, socialTitle: 'S', socialDescription: 'D', socialImage: TWO })
    expect(own.social).toEqual({ title: 'S', description: 'D', image: { mode: 'chosen', image: TWO } })
  })

  it('are never sent as a choice with no image behind it, which the server would refuse', () => {
    expect(propertiesBody({ ...NO_PROPERTIES, excerpt: '', mode: 'chosen', image: null, alt: '' }).featured).toEqual({ mode: 'first', alt: '' })
  })

  it('count as set for a reader only when something was decided', () => {
    expect(anySet(NO_PROPERTIES, '')).toBe(false)
    expect(anySet({ ...NO_PROPERTIES, excerpt: '  ' }, '')).toBe(false)
    expect(anySet({ ...NO_PROPERTIES, excerpt: 'x' }, '')).toBe(true)
    expect(anySet({ ...NO_PROPERTIES, mode: 'none' }, '')).toBe(true)
    for (const one of [{ socialTitle: 'S' }, { socialDescription: 'D' }, { socialImage: ONE }]) expect(anySet({ ...NO_PROPERTIES, ...one }, '')).toBe(true)
    expect(anySet({ ...NO_PROPERTIES, alt: 'a' }, '')).toBe(true)
    expect(anySet(NO_PROPERTIES, 'a-slug')).toBe(true)
  })
})

describe('the draft images', () => {
  const nested = doc({ type: 'paragraph', content: [{ type: 'text', text: 'x' }] }, { type: 'blockquote', content: [pic(`/api/uploads/${ONE}`, 'First one')] }, pic('https://other.example/a.png', '', 'A title'), pic(`/api/uploads/${TWO}`), pic(`/api/uploads/${ONE}`, 'Again'))

  it('are listed in order, with each description and the upload it is', () => {
    expect(draftImages(nested)).toEqual([
      { src: `/api/uploads/${ONE}`, id: ONE, alt: 'First one' },
      { src: 'https://other.example/a.png', id: null, alt: 'A title' },
      { src: `/api/uploads/${TWO}`, id: TWO, alt: '' },
      { src: `/api/uploads/${ONE}`, id: ONE, alt: 'Again' },
    ])
  })

  it('offer the draft’s own uploads once each, and not another site’s images', () => {
    expect(choices(nested).map((i) => i.id)).toEqual([ONE, TWO])
    // And only those of this brief, where that is known: another brief's upload is refused by the server.
    expect(choices(nested, (id) => id === TWO).map((i) => i.id)).toEqual([TWO])
  })

  it('share the featured image unless another was chosen', () => {
    const blank = { ...NO_PROPERTIES, mode: 'none' as const }
    expect(socialImageOf(NO_PROPERTIES, nested, keptAddresses)?.src).toBe(`/api/uploads/${ONE}`)
    expect(socialImageOf(blank, nested, keptAddresses)).toBeNull()
    expect(socialImageOf({ ...blank, socialImage: TWO }, nested, keptAddresses)?.src).toBe(`/api/uploads/${TWO}`)
  })

  it('give the featured image as the page shows it, with the alt text from the draft until one is set', () => {
    const shown = { ...keptAddresses, shown: (src: string) => `shown:${src}` }
    expect(featuredOf(NO_PROPERTIES, nested, shown)).toEqual({ src: `/api/uploads/${ONE}`, shown: `shown:/api/uploads/${ONE}`, alt: 'First one', own: true })
    expect(featuredOf({ ...NO_PROPERTIES, alt: 'Mine' }, nested, shown)?.alt).toBe('Mine')
    expect(featuredOf({ ...NO_PROPERTIES, mode: 'none' }, nested, shown)).toBeNull()
    expect(featuredOf(NO_PROPERTIES, doc({ type: 'paragraph' }), shown)).toBeNull()
  })

  it('use the chosen upload, with its description from the draft when the text shows it, and none when it does not', () => {
    const chosen = featuredOf({ ...NO_PROPERTIES, excerpt: '', mode: 'chosen', image: TWO, alt: '' }, nested, keptAddresses)
    expect(chosen).toMatchObject({ src: `/api/uploads/${TWO}`, alt: '', own: true })
    const absent = featuredOf({ ...NO_PROPERTIES, excerpt: '', mode: 'chosen', image: '33333333-3333-4333-8333-333333333333', alt: '' }, nested, keptAddresses)
    expect(absent).toMatchObject({ src: '/api/uploads/33333333-3333-4333-8333-333333333333', alt: '' })
    expect(featuredOf({ ...NO_PROPERTIES, excerpt: '', mode: 'chosen', image: ONE, alt: '' }, nested, keptAddresses)?.alt).toBe('First one')
  })
})
