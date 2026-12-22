import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { handle } from '../src/index.ts'
import type { Rendered } from '../src/index.ts'
import { CASES } from './cases.ts'
import { a, br, code, doc, h, img, li, OTHER, p, quote, t, table, td, titled, ul, up, UPLOAD, type J } from './nodes.ts'
import { UNTRIED } from './untried.ts'

const SITE = 'https://wp.example.test'
const PICTURE = `${SITE}/wp-content/uploads/2026/12/pricing-table.png`
const media = { [UPLOAD]: { id: 8, url: PICTURE } }
const ask = (d: unknown, m: unknown = media) => handle({ op: 'wordpress', doc: d, media: m }) as Rendered & { error?: { code: string; message: string; uploads?: string[] } }
const content = (...nodes: J[]) => ask(titled(...nodes)).content

type Fixture = { cases: Record<string, { markup: string }> }
const spike = (JSON.parse(readFileSync(new URL('../../../backend/tests/fixtures/wordpress/captured/blocks/markup.json', import.meta.url), 'utf8')) as Fixture).cases

/** Every tag and comment in the markup is one this package writes, closed in order, with only its own attributes. */
function wellFormed(markup: string) {
  const open: string[] = []
  const bare = markup.replace(/<!-- (\/?)wp:([a-z-]+)( \{[^<>]*\})? -->/g, (_, end: string, name: string) => {
    if (!end) open.push(name)
    else expect(open.pop()).toBe(name)
    return ''
  })
  expect(open).toEqual([])
  const tags: string[] = []
  const left = bare.replace(/<(\/?)([a-z][a-z0-9]*)((?: [a-z-]+="[^"<>]*")*)(\/?)>/g, (_, end: string, name: string, attrs: string, self: string) => {
    expect('p h1 h2 h3 h4 h5 h6 ul ol li blockquote pre code hr figure figcaption img table thead tbody tr th td strong em u s mark a br'.split(' ')).toContain(name)
    for (const [, attr] of attrs.matchAll(/ ([a-z-]+)="/g)) {
      expect(['class', 'style', 'href', 'src', 'alt', 'title', 'start', 'scope', 'colspan', 'rowspan', 'data-align']).toContain(attr)
    }
    if (end) expect(tags.pop()).toBe(name)
    else if (!self && name !== 'br') tags.push(name)
    return ''
  })
  expect(tags).toEqual([])
  expect(left).not.toMatch(/[<>[]/)
}

describe('what the spike checked in WordPress', () => {
  it('has a draft for every entry', () => expect(Object.keys(CASES).sort()).toEqual(Object.keys(spike).sort()))

  it.each(Object.keys(CASES))('%s', (name) => {
    let expected = spike[name]!.markup.replaceAll('{{SITE}}', SITE)
    if (name === 'image-escaping') expected = expected.replace('<em>emphasis</em>', 'emphasis').replace('<a href="https://example.com/">link</a>', 'link')
    expect(content(CASES[name]!)).toBe(expected)
  })
})

describe('what the spike did not try', () => {
  it.each(Object.entries(UNTRIED))('%s', (_, nodes) => {
    const markup = content(...nodes)
    wellFormed(markup)
    expect(markup).toMatchSnapshot()
  })
})

describe('the title', () => {
  it('is the first heading, and is not in the content', () => {
    const out = ask(doc(p('Before'), h(2, 'The ', t('best', 'bold'), br, 'guide'), h(1, 'Next')))
    expect(out.title).toBe('The best guide')
    expect(out.content).not.toContain('guide')
    expect(out.content).toContain('<h1 class="wp-block-heading">Next</h1>')
  })
  it('comes escaped for WordPress too', () => {
    const out = ask(doc(h(1, 'Fish & <script>alert(1)</script>')))
    expect(out.title).toBe('Fish & <script>alert(1)</script>')
    expect(out.title_html).toBe('Fish &amp; &lt;script&gt;alert(1)&lt;/script&gt;')
    expect(out.content).toBe('')
  })
  it.each([['no heading', doc(p('Words'))], ['an empty one', doc(h(1), h(2, 'Later'))], ['one only in a quote', doc(quote(h(1, 'Q')))], ['nothing', doc()]])('is asked for with %s', (_, d) => {
    for (const op of ['wordpress', 'images']) {
      const out = handle({ op, doc: d, media: {} })
      expect(out).toEqual({ error: { code: 'no_title', message: expect.stringContaining('needs a title') } })
    }
  })
})

describe('images', () => {
  const outside = 'https://images.example.org/a.png'
  const draft = titled(up(), ul(li(p('x'), up({}, OTHER))), table([td([up()])]), img({ src: outside }), img({ src: outside }))
  it('are found before any is in WordPress', () => {
    expect(handle({ op: 'images', doc: draft })).toEqual({ title: 'Title', uploads: [UPLOAD, OTHER], outside_images: [outside] })
  })
  it('stop the send, all named, when WordPress does not have them', () => {
    expect(ask(draft, {})).toEqual({ error: { code: 'missing_uploads', message: expect.stringContaining('2 images'), uploads: [UPLOAD, OTHER] } })
    expect(ask(draft).error?.uploads).toEqual([OTHER])
  })
  it('are listed with the content', () => {
    const out = ask(draft, { ...media, [OTHER.toUpperCase()]: { id: 9, url: `${SITE}/b.png` } })
    expect([out.uploads, out.outside_images]).toEqual([[UPLOAD, OTHER], [outside]])
    expect(out.content).not.toContain('/api/')
  })
  it.each(['javascript:alert(1)', 'data:image/png;base64,AAAA', '/img/a.png', 'https:/a.example/a.png', 'https:a.example/a.png', 'https:///a.example/a.png', '/api/uploads/nope', 'a.png', '', null, 7])('at %s are left out', (src) => {
    const out = ask(titled(img({ src, caption: 'Cap' }), p('After')))
    expect(out.content).toBe('<!-- wp:paragraph -->\n<p>After</p>\n<!-- /wp:paragraph -->')
    expect(out.left_out.images).toEqual([typeof src === 'string' ? src : ''])
  })
  it('that follow the page they are on get a whole address', () => {
    expect(content(img({ src: '//cdn.example.org/a.png' }))).toContain('src="https://cdn.example.org/a.png"')
  })
  it('saved inside the title are kept', () => {
    const out = ask(doc(h(1, 'T', img({ src: outside })), p('After')))
    expect(out.title).toBe('T')
    expect(out.outside_images).toEqual([outside])
    expect(out.content).toMatch(/^<!-- wp:image[\s\S]*After/)
  })
  it('saved inside text follow it', () => {
    expect(content(p('Before', img({ src: outside }), ' after'))).toMatch(/<p>Before after<\/p>[\s\S]*wp:image/)
  })
})

describe('an address that leads to an image on this install', () => {
  const id = UPLOAD
  const tail = `/api/uploads/${id}/SECRET`
  const host = 'app.example.test'
  const forms = [
    tail, `../..${tail}`, `https://${host}${tail}`, `//${host}${tail}`, `https:/${host}${tail}`, `https:${host}${tail}`, `https:\\\\${host}${tail}`, `HTTP://${host.toUpperCase()}:8080${tail}`,
    // Three or more slashes, with no scheme.
    `///${host}${tail}`, `////${host}${tail}`, `/\\/${host}${tail}`, `/\t//${host}${tail}`, `///${host}/api/shared/SECRET/uploads/${id}`,
    // Dot segments, plain and encoded, beside empty and encoded ones.
    `https://${host}/api//../uploads/${id}/SECRET`, `https://${host}/api/x//../../uploads/${id}/SECRET`, `https://${host}/api/a%2Fb/../uploads/${id}/SECRET`,
    `https://${host}/api/%252e%252e/../uploads/${id}/SECRET`, `https://${host}//..${tail}`, `https://${host}/api//%2e%2E/shared/SECRET/uploads/${id}`,
    // Something before an @.
    `https://[@${host}${tail}`, `https://]@${host}${tail}`, `https://a:[x]@${host}${tail}`, `https://\u2100@${host}${tail}`, `https://\uff1f@${host}${tail}`, `//[@${host}${tail}`, `https:[@${host}${tail}`,
    // Host names a browser folds.
    `https://${host}.${tail}`, `https://${host}\u3002${tail}`, `https://${host}\uff61${tail}`, `https://${host}%E3%80%82${tail}`, `https://a\u2064pp.example.test${tail}`, `https://a\u{e0100}pp.example.test${tail}`, `https://\uff41pp.example.test${tail}`,
    // Encoded paths, and an id in its other forms.
    `https://${host}/%61pi/%75ploads/${id}/SECRET`, `https://${host}/api%2Fuploads%2F${id}%2FSECRET`, `https://${host}/api/%2575ploads/${id}/SECRET`, `https://${host}/api/v1/uploads/${id}/SECRET`,
    `https://${host}/api/uploads/${id.replaceAll('-', '').toUpperCase()}/SECRET`, `https://${host}/api/uploads/%7B${id}%7D/SECRET`, `https://${host}/api/uploads/urn:uuid:${id}/SECRET`,
  ]
  const send = (node: J, m: unknown) => handle({ op: 'wordpress', doc: titled(node), media: m, hosts: [host] }) as ReturnType<typeof ask>
  it.each(forms)('is that image, and never written: %j', (address) => {
    expect(send(img({ src: address }), {}).error?.uploads).toEqual([id])
    expect(send(img({ src: address }), media).content).toContain(`src="${PICTURE}"`)
    expect(send(p(t('x', a(address))), media).content).toContain(`<a href="${PICTURE}">x</a>`)
    const dropped = send(p(t('x', a(address))), {})
    expect(dropped.content).toContain('<p>x</p>')
    expect(dropped.left_out.links).toEqual([`/api/uploads/${id}`])
    expect(JSON.stringify([send(img({ src: address }), media), dropped])).not.toContain('SECRET')
  })
  it.each([`https://other.example${tail}`, `https://not${host}${tail}`, `https://${host}.other.example${tail}`, `https://${host}/pricing`, `https://${host}/wp-content/uploads/a.png`, `https://${host}/docs/api/my-uploads/${id}/a.pdf`, `https://other.example/?u=https://third.example${tail}`])('is not one elsewhere: %s', (address) => {
    expect(send(img({ src: address }), {}).outside_images).toEqual([address])
    expect(send(p(t('x', a(address))), {}).content).toContain(`<a href="${address}">x</a>`)
  })
  it.each([
    `https://proxy.example/?url=https://${host}${tail}`, `https://proxy.example/?url=${encodeURIComponent(encodeURIComponent(`https://${host}${tail}`))}`, `https://archive.example/2026/https://${host}/api/shared/SECRET/uploads/${id}`,
    `ftp://${host}${tail}`, `view-source:https://${host}${tail}`, `view-source:https:\\\\${host}${tail.replaceAll('/', '\\')}`, `javascript:https://${host}${tail}`, `https://[::1/${host}${tail}`, `https://${host}/api/uploads/a/${id}/SECRET`,
  ])('is left out when it is only named, with no key kept: %j', (address) => {
    const out = send(img({ src: address }), media)
    expect([out.content, out.left_out.images]).toEqual(['', [`/api/uploads/${id}`]])
    const link = send(p(t('x', a(address))), media)
    expect(link.content).toContain('<p>x</p>')
    expect(link.left_out.links).toEqual([`/api/uploads/${id}`])
  })
  it('is not a photo on a WordPress site beside this install', () => {
    for (const address of [`https://www.example.test/wp-content/uploads/2026/12/${id}.png`, `https://example.test/wp-content/uploads/2026/photo.png?v=${id.replaceAll('-', '')}`]) {
      expect(handle({ op: 'images', doc: titled(img({ src: address })), hosts: ['.example.test'] })).toMatchObject({ uploads: [], outside_images: [address] })
    }
  })
  it('is found quickly however long the address', () => {
    const start = performance.now()
    for (const long of [`https://a${'.'.repeat(500_000)}b/`, `/api${'/uploads/0-'.repeat(100_000)}`, `/uploads/${'0-'.repeat(20)}${'-'.repeat(500_000)}`, `a${' '.repeat(500_000)}b`]) send(p(t('x', a(long))), {})
    expect(performance.now() - start).toBeLessThan(5000)
  })
  it('knows a host by a name that covers those under it, and by its number', () => {
    for (const [hosts, at] of [[['.example.test'], host], [['.example.test'], 'example.test'], [['::1'], '[::1]:8000'], [['[::1]'], '[0:0::1]'], [['127.0.0.1'], '127.1'], [['bücher.example'], 'xn--bcher-kva.example']] as const) {
      expect(handle({ op: 'images', doc: titled(img({ src: `http://${at}${tail}` })), hosts })).toMatchObject({ uploads: [id], outside_images: [] })
    }
  })
})

describe('links', () => {
  it.each([
    'javascript:alert(1)', ' JavaScript:alert(1)', 'java\nscript:alert(1)', 'java\u0001script:alert(1)', 'java\u007fscript:alert(1)',
    '\ufeffjavascript:alert(1)', '\u00a0javascript:alert(1)', '\u007fjavascript:alert(1)', 'vbscript:x', 'data:text/html,<script>1</script>', 'file:///etc/passwd',
  ])('that would run as code are dropped and their words kept: %j', (href) => {
    const out = ask(titled(p('Go ', t('here', a(href), 'bold'), ' now')))
    expect(out.content).toContain('<p>Go <strong>here</strong> now</p>')
    expect(out.left_out.links).toEqual([href])
  })
  it.each(['https://a.example/x', 'mailto:a@example.com', 'tel:+61400000000', '/pricing', '#part', 'example.com/page', 'https://a.example//x', 'https:/about', 'https:?q=1', 'https://a.example/?u=https://b.example/x'])('to %s are kept', (href) => {
    expect(content(p(t('here', a(href))))).toContain(`<a href="${href}">here</a>`)
  })
  it.each([null, '', 5, { toString: 'x' }])('to nothing are words: %j', (href) => {
    const out = ask(titled(p(t('here', a(href)))))
    expect(out.content).toContain('<p>here</p>')
    expect(out.left_out.links).toEqual([])
  })
  it('to an upload go to the media library, or are dropped', () => {
    const out = ask(titled(p(t('one', a(`/api/uploads/${UPLOAD}`)), ' ', t('two', a(`/api/uploads/${OTHER}`)))))
    expect(out.content).toContain(`<p><a href="${PICTURE}">one</a> two</p>`)
    expect(out.left_out.links).toEqual([`/api/uploads/${OTHER}`])
  })
  it('carry the address and nothing else, once', () => {
    const extra: J = { type: 'text', text: 'x', marks: [{ type: 'link', attrs: { href: '/a', onclick: 'alert(1)', target: '_blank', class: 'c' } }, { type: 'link', attrs: { href: '/b' } }] }
    expect(content(p(extra))).toContain('<p><a href="/a">x</a></p>')
  })
})

describe('a draft no editor wrote', () => {
  const bad = '"><script>alert(1)</script>-->'
  it('has only known attributes read', () => {
    const markup = content(
      h(bad, 'A'), h(7, 'B'), h(3.5, 'C'),
      { type: 'orderedList', attrs: { start: bad, type: bad }, content: [li(p('x'))] },
      { type: 'orderedList', attrs: { start: 1e99, type: '__proto__' }, content: [li(p('x'))] },
      up({ width: bad, align: bad }), up({ width: -5, align: 'wide' }), up({ width: 50.5 }), up({ width: '50' }),
      table([td('x', { colspan: bad, rowspan: bad, align: bad }), td('y', { colspan: -1, rowspan: 0 })]),
    )
    wellFormed(markup)
    expect(markup).not.toMatch(/script|proto|resized|colspan|rowspan|data-align|start/)
  })
  it('keeps the words of nodes and marks it does not know', () => {
    const markup = content(
      { type: 'script', attrs: { src: 'x' }, content: [t('one')] },
      { type: '__proto__', content: [p(t('two', 'constructor', 'toString', '<b>'))] },
      { type: 'html', text: 'three', content: [{ type: 'text', text: 'four' }] },
      t('five'), br, t('six'),
      ul(p('seven'), t('eight')),
    )
    wellFormed(markup)
    for (const word of ['one', 'two', 'four', 'five<br>six', '<li>seven</li>', '<li>eight</li>']) expect(markup).toContain(word)
  })
  it('survives the wrong types everywhere', () => {
    const junk = { type: 'doc', content: [h(1, 'T'), null, 5, 'x', [], { type: 9 }, { type: 'paragraph', content: 'x' }, { type: 'paragraph', content: [{ type: 'text', text: 5, marks: 'x' }, { type: 'text', text: 'ok', marks: [null, 3, { type: {} }] }], attrs: [] }] }
    expect(ask(junk).content).toBe('<!-- wp:paragraph -->\n<p>ok</p>\n<!-- /wp:paragraph -->')
  })
  it('is never swapped for an embed, whatever ends the address', () => {
    for (const end of ['', '\u00a0y.mp4', '\u2003y.mp4', '\ufeffy.mp4', '\u2028', '\u0085', ' words']) {
      expect(content(p(`https://a.example/x${end}`), code(`a\n\thttp://a.example/x${end}`))).not.toMatch(/https?:\/\//)
    }
  })
  it('has no words in a node that is not text', () => {
    const out = ask(doc({ ...h(1, 'T'), text: 'secret' }, { type: 'codeBlock', content: [{ type: 'x', text: 'secret', content: [t('kept')] }] }))
    expect(JSON.stringify(out)).not.toContain('secret')
    expect(out.content).toContain('<code>kept</code>')
  })
  it('loses control characters', () => expect(content(p('a\u0000b\u0008c\u007fd'))).toContain('<p>abcd</p>'))
  it('is quick on long runs of blank lines', () => {
    const start = performance.now()
    content({ type: 'codeBlock', content: [t(`x${'\n'.repeat(500_000)}y`)] }, p(' '.repeat(500_000) + 'x'))
    for (const separator of ['\u2028', '\u2029', '\u00a0']) content(p(separator.repeat(500_000) + 'x'), code(separator.repeat(500_000) + 'x'))
    expect(performance.now() - start).toBeLessThan(5000)
  })
})

describe('the request', () => {
  it.each([
    null, [], {}, { op: 'nope', doc: titled() }, { op: 'wordpress', media: {} }, { op: 'wordpress', doc: { type: 'paragraph' }, media: {} },
    { op: 'wordpress', doc: titled() }, { op: 'wordpress', doc: titled(), media: [] }, { op: 'wordpress', doc: titled(), media: {}, hosts: 'x' }, { op: 'images', doc: titled(), hosts: [1] },
    ...[{ id: 0, url: PICTURE }, { id: '8', url: PICTURE }, { id: 8, url: 'javascript:1' }, { id: 8 }, null].map((m) => ({ op: 'wordpress', doc: titled(), media: { [UPLOAD]: m } })),
  ])('is refused when malformed: %j', (request) => {
    expect(handle(request)).toEqual({ error: { code: 'bad_request', message: expect.any(String) } })
  })
  it('gives the same answer each time', () => expect(ask(titled(...Object.values(CASES)))).toEqual(ask(titled(...Object.values(CASES)))))
})
