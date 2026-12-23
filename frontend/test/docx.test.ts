import { strFromU8, unzipSync } from 'fflate'
import { describe, expect, it } from 'vitest'
import { toDocx } from '../src/lib/docx'
import { linkAddresses } from '../src/lib/image-address'

const t = (text: string, ...marks: object[]) => ({ type: 'text', text, ...(marks.length && { marks }) })
const p = (...content: object[]) => ({ type: 'paragraph', content })
const li = (...content: object[]) => ({ type: 'listItem', content })
const cell = (type: string, text: string) => ({ type, content: [p(t(text))] })
// The smallest PNG there is: one transparent pixel.
const PIXEL = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='), (c) => c.charCodeAt(0))

const doc = {
  type: 'doc',
  content: [
    { type: 'heading', attrs: { level: 1 }, content: [t('Gutter cleaning cost guide')] },
    p(t('Most homes pay '), t('between $150 and $250', { type: 'bold' }), t('. See the '), t('price list', { type: 'link', attrs: { href: 'https://example.com/prices' } }), t('.')),
    { type: 'bulletList', content: [li(p(t('Single storey')), { type: 'bulletList', content: [li(p(t('With guards')))] })] },
    { type: 'orderedList', content: [li(p(t('Book'))), li(p(t('Pay')))] },
    { type: 'blockquote', content: [p(t('Worth every dollar.'))] },
    { type: 'horizontalRule' },
    { type: 'table', content: [{ type: 'tableRow', content: [cell('tableHeader', 'Job'), cell('tableHeader', 'Cost')] }, { type: 'tableRow', content: [cell('tableCell', 'Clean'), cell('tableCell', '$150')] }] },
    { type: 'image', attrs: { src: 'https://example.com/found.png', alt: 'A clean gutter' } },
    { type: 'image', attrs: { src: 'https://example.com/blocked.png', alt: 'A blocked gutter' } },
  ],
}

describe('toDocx', () => {
  it('writes a Word file with the draft’s structure', async () => {
    const picture = async (src: string) => (src.includes('found') ? { data: PIXEL.buffer as ArrayBuffer, type: 'png' as const, width: 1200, height: 600 } : null)
    const blob = await toDocx(doc, { title: 'gutter cleaning cost', picture })
    const files = unzipSync(new Uint8Array(await blob.arrayBuffer()))
    const xml = strFromU8(files['word/document.xml']!)
    const links = strFromU8(files['word/_rels/document.xml.rels']!)

    expect(xml).toContain('<w:pStyle w:val="Heading1"/>')
    expect(xml).toContain('Gutter cleaning cost guide')
    expect(xml).toMatch(/<w:b\/>.*between \$150 and \$250/s)
    expect(xml).toContain('<w:hyperlink')
    expect(links).toContain('https://example.com/prices')
    // Bullets two levels deep, and a numbered list.
    expect(xml).toContain('<w:ilvl w:val="1"/>')
    expect(xml.match(/<w:numPr>/g)!.length).toBe(4)
    expect(xml).toContain('<w:tbl>')
    expect(xml).toContain('<w:tblHeader/>')
    // The picture that could be read is in the file, scaled to the page; the other is a link to where it lives.
    expect(Object.keys(files).some((name) => name.startsWith('word/media/'))).toBe(true)
    expect(xml).toContain('A clean gutter')
    expect(xml).toContain('Image: A blocked gutter')
    expect(links).toContain('https://example.com/blocked.png')
  })

  it('puts the page properties in custom document properties and none in the text', async () => {
    const custom: [string, string][] = [['slug', 'gutter-guide'], ['excerpt', 'A short excerpt.'], ['image', 'https://oo.example/a.png'], ['image_alt', 'A gutter']]
    const files = unzipSync(new Uint8Array(await (await toDocx(doc, { title: 'Gutter guide', description: 'What it costs.', custom })).arrayBuffer()))
    const props = strFromU8(files['docProps/custom.xml']!)
    for (const [name, value] of custom) {
      expect(props).toContain(`name="${name}"`)
      expect(props).toContain(value)
    }
    const core = strFromU8(files['docProps/core.xml']!)
    expect(core).toContain('Gutter guide')
    expect(core).toContain('What it costs.')
    const text = strFromU8(files['word/document.xml']!)
    expect(text).not.toContain('gutter-guide')
    expect(text).not.toContain('A short excerpt.')
    // With none, the custom part holds no property.
    const bare = unzipSync(new Uint8Array(await (await toDocx(doc, { title: 'x' })).arrayBuffer()))
    expect(strFromU8(bare['docProps/custom.xml']!)).not.toContain('name=')
  })

  it('fetches an upload from where this person may see it, and links one it cannot hold to its address outside', async () => {
    const asked: string[] = []
    const picture = async (src: string) => { asked.push(src); return null }
    const upload = { type: 'doc', content: [{ type: 'image', attrs: { src: '/api/uploads/1f0e', alt: 'A jar' } }] }
    // The list of links holds random IDs, which never have a ~, so none can contain this by chance.
    const TOKEN = 'share~token'
    const blob = await toDocx(upload, { title: 'jar', picture, addresses: linkAddresses('https://oo.example', TOKEN, () => ({ '1f0e': '/api/uploads/1f0e/l1nk/k3y' })) })
    const links = strFromU8(unzipSync(new Uint8Array(await blob.arrayBuffer()))['word/_rels/document.xml.rels']!)
    expect(asked).toEqual([`/api/shared/${TOKEN}/uploads/1f0e`])
    expect(links).toContain('https://oo.example/api/uploads/1f0e/l1nk/k3y')
    expect(links).not.toMatch(/share(~|%7E)token/i)
  })
})
