import { describe, expect, it } from 'vitest'
import { fileName, pageOf, toHtml, toMarkdown, safeLink } from '../src/lib/export'
import { NO_PROPERTIES } from '../src/lib/properties'
import { linkAddresses } from '../src/lib/image-address'

const text = (t: string, ...marks: string[]) => ({ type: 'text', text: t, marks: marks.map((type) => ({ type })) })

describe('toMarkdown', () => {
  it('writes headings, paragraphs and marks', () => {
    const doc = {
      type: 'doc',
      content: [
        { type: 'heading', attrs: { level: 1 }, content: [text('Sourdough starter')] },
        { type: 'paragraph', content: [text('Feed it '), text('daily ', 'bold'), text('with flour', 'italic'), text('.')] },
        { type: 'heading', attrs: { level: 2 }, content: [text('What you need')] },
      ],
    }
    expect(toMarkdown(doc)).toBe('# Sourdough starter\n\nFeed it **daily** *with flour*.\n\n## What you need\n')
  })

  it('writes an image with its description', () => {
    const doc = { type: 'doc', content: [{ type: 'image', attrs: { src: 'https://a.example/jar (1).png', alt: 'A [glass] jar' } }, { type: 'image', attrs: {} }] }
    expect(toMarkdown(doc)).toBe('![A \\[glass\\] jar](https://a.example/jar%20%281%29.png)\n')
  })

  it('writes nested lists, numbered lists and quotes', () => {
    const item = (...content: object[]) => ({ type: 'listItem', content })
    const p = (t: string) => ({ type: 'paragraph', content: [text(t)] })
    const doc = {
      type: 'doc',
      content: [
        { type: 'bulletList', content: [item(p('Flour'), { type: 'bulletList', content: [item(p('Wholemeal'))] }), item(p('Water'))] },
        { type: 'orderedList', attrs: { start: 1 }, content: [item(p('Mix')), item(p('Wait'))] },
        { type: 'blockquote', content: [p('Patience.')] },
      ],
    }
    expect(toMarkdown(doc)).toBe('- Flour\n  - Wholemeal\n- Water\n\n1. Mix\n2. Wait\n\n> Patience.\n')
  })

  it('escapes text that would turn into formatting', () => {
    const doc = { type: 'doc', content: [{ type: 'paragraph', content: [text('# not a heading, 2 * 3 = 6')] }, { type: 'paragraph', content: [text('1. not a list')] }] }
    expect(toMarkdown(doc)).toBe('\\# not a heading, 2 \\* 3 = 6\n\n1\\. not a list\n')
  })

  it('links and inline code', () => {
    const doc = { type: 'doc', content: [{ type: 'paragraph', content: [
      { type: 'text', text: 'the guide', marks: [{ type: 'link', attrs: { href: 'https://example.com/a' } }] }, text(' and '), text('a*b', 'code'),
    ] }] }
    expect(toMarkdown(doc)).toBe('[the guide](https://example.com/a) and `a*b`\n')
  })

  it('leaves out an address that would run as code, and keeps the words', () => {
    const link = (href: string) => ({ type: 'paragraph', content: [{ type: 'text', text: 'here', marks: [{ type: 'link', attrs: { href } }] }] })
    const doc = {
      type: 'doc',
      content: [link('javascript:alert(1)'), link(' JaVa\tScript:alert(1)'), link('data:text/html,x'), link('/guide#top'), link('mailto:sam@example.com'), { type: 'image', attrs: { src: 'javascript:alert(1)', alt: 'x' } }],
    }
    expect(toMarkdown(doc)).toBe('here\n\nhere\n\nhere\n\n[here](/guide#top)\n\n[here](mailto:sam@example.com)\n')
    expect([safeLink('https://a.example'), safeLink('example.com/page'), safeLink('tel:+61400000000'), safeLink('vbscript:x')]).toEqual([true, true, true, false])
  })

  it('writes strikethrough and a dividing line, and drops underline, which Markdown does not have', () => {
    const doc = {
      type: 'doc',
      content: [
        { type: 'paragraph', content: [text('Old price', 'strike'), text(' and '), text('new price', 'underline')] },
        { type: 'horizontalRule' },
        { type: 'paragraph', content: [text('After')] },
      ],
    }
    expect(toMarkdown(doc)).toBe('~~Old price~~ and new price\n\n---\n\nAfter\n')
  })

  it('writes a highlight and a deep heading', () => {
    const doc = { type: 'doc', content: [{ type: 'heading', attrs: { level: 5 }, content: [text('Deep')] }, { type: 'paragraph', content: [text('Keep '), text('this', 'highlight')] }] }
    expect(toMarkdown(doc)).toBe('##### Deep\n\nKeep ==this==\n')
  })

  it('writes a table as a pipe table', () => {
    const p = (t: string) => ({ type: 'paragraph', content: [text(t)] })
    const row = (type: string, ...cells: object[][]) => ({ type: 'tableRow', content: cells.map((content) => ({ type, content })) })
    const doc = {
      type: 'doc',
      content: [{ type: 'table', content: [row('tableHeader', [p('Job')], [p('Cost')]), row('tableCell', [p('Clean'), p('single storey')], [p('$150 | $250')]), row('tableCell', [p('Guards')])] }],
    }
    expect(toMarkdown(doc)).toBe('| Job | Cost |\n| --- | --- |\n| Clean<br>single storey | $150 \\| $250 |\n| Guards |  |\n')
  })
})

describe('fileName', () => {
  it('makes a safe name from the keyword', () => {
    expect(fileName('How to make: Sourdough Starter?', 'md')).toBe('how-to-make-sourdough-starter.md')
    expect(fileName('???', 'html')).toBe('draft.html')
  })
})

describe('SEO title and meta description in exports', () => {
  const doc = { type: 'doc', content: [{ type: 'paragraph', content: [text('Body')] }] }

  it('go in Markdown front matter, quoted so any text is safe', () => {
    const head = { title: '  Sourdough: a "starter" guide ', description: 'Flour, water\nand time.' }
    expect(toMarkdown(doc, undefined, head)).toBe('---\ntitle: "Sourdough: a \\"starter\\" guide"\ndescription: "Flour, water\\nand time."\n---\n\nBody\n')
  })

  it('leave Markdown as it was when neither is written, and carry the one that is', () => {
    expect(toMarkdown(doc, undefined, { title: ' ', description: '' })).toBe('Body\n')
    expect(toMarkdown(doc, undefined, { title: '', description: 'Short.' })).toBe('---\ndescription: "Short."\n---\n\nBody\n')
  })

  it('make a whole HTML page with the title and description tags, escaped', () => {
    const html = toHtml('<p>Body <img src="/api/uploads/a.png"></p>', { title: 'Tom & Jerry <3', description: 'Say "hi"' }, linkAddresses('https://oo.example', 'tok', () => ({ 'a.png': '/api/uploads/a.png/l1nk/k3y' })).outside)
    expect(html).toBe(
      '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n<title>Tom &amp; Jerry &lt;3</title>\n<meta name="description" content="Say &quot;hi&quot;">\n<meta property="og:title" content="Tom &amp; Jerry &lt;3">\n<meta property="og:description" content="Say &quot;hi&quot;">\n</head>\n<body>\n<p>Body <img src="https://oo.example/api/uploads/a.png/l1nk/k3y"></p>\n</body>\n</html>\n',
    )
    expect(toHtml('<p>x</p>', { title: '', description: '' })).not.toContain('<title>')
  })
})

describe('page properties in exports', () => {
  const ID = '1f0e0000-0000-4000-8000-000000000000'
  const addresses = linkAddresses('https://oo.example', 'tok', () => ({ [ID]: `/api/uploads/${ID}/l1nk/k3y` }))
  const doc = {
    type: 'doc',
    content: [
      { type: 'paragraph', content: [text('Body')] },
      { type: 'image', attrs: { src: `/api/uploads/${ID}`, alt: 'A clean gutter' } },
    ],
  }
  const meta = { title: 'Gutter guide', description: 'What it costs.' }
  const set = { ...NO_PROPERTIES, excerpt: 'A short, plain "excerpt".\nOn two lines.' }
  const page = pageOf(meta, 'gutter-guide', set, doc, addresses.outside, addresses, 'example.com.au')

  it('are worked out from the draft as it stands, with the featured image at its address outside the app', () => {
    expect(page).toEqual({
      title: 'Gutter guide',
      description: 'What it costs.',
      slug: 'gutter-guide',
      excerpt: 'A short, plain "excerpt".\nOn two lines.',
      image: `https://oo.example/api/uploads/${ID}/l1nk/k3y`,
      imageAlt: 'A clean gutter',
      url: 'https://example.com.au/gutter-guide',
    })
  })

  it('go in Markdown front matter after the title and description, and never in the body', () => {
    const md = toMarkdown(doc, addresses.outside, page)
    expect(md.split('---\n')[1]).toBe(
      'title: "Gutter guide"\ndescription: "What it costs."\nslug: "gutter-guide"\nexcerpt: "A short, plain \\"excerpt\\".\\nOn two lines."\nimage: "https://oo.example/api/uploads/' + ID + '/l1nk/k3y"\nimage_alt: "A clean gutter"\n',
    )
    const body = md.split('---\n')[2]!
    expect(body).not.toContain('slug')
    expect(body).not.toContain('excerpt')
    expect(body).not.toContain('image_alt')
  })

  it('go in the HTML head, with Open Graph falling back to the SEO fields, and never in the body', () => {
    const html = toHtml('<p>Body</p>', page, addresses.outside)
    const head = html.slice(0, html.indexOf('</head>'))
    expect(head).toContain('<meta property="og:title" content="Gutter guide">')
    expect(head).toContain('<meta property="og:description" content="What it costs.">')
    expect(head).toContain(`<meta property="og:image" content="https://oo.example/api/uploads/${ID}/l1nk/k3y">`)
    expect(head).toContain('<meta property="og:url" content="https://example.com.au/gutter-guide">')
    expect(head).toContain('<meta name="openoptimize:slug" content="gutter-guide">')
    expect(head).toContain('<meta name="openoptimize:excerpt" content="A short, plain &quot;excerpt&quot;.\nOn two lines.">')
    const body = html.slice(html.indexOf('<body>'))
    expect(body).toBe('<body>\n<p>Body</p>\n</body>\n</html>\n')
  })

  it('carry the social fields only when set, and share those over the page’s own', () => {
    const OTHER = '2f0e0000-0000-4000-8000-000000000000'
    const both = linkAddresses('https://oo.example', 'tok', () => ({ [ID]: `/api/uploads/${ID}/l1nk/k3y`, [OTHER]: `/api/uploads/${OTHER}/l1nk/k3y` }))
    const shared = pageOf(meta, '', { ...NO_PROPERTIES, socialTitle: ' Clean "gutters" ', socialDescription: 'Do it safely.', socialImage: OTHER }, doc, both.outside, both)
    expect(toMarkdown(doc, both.outside, shared).split('---\n')[1]).toBe(
      `title: "Gutter guide"\ndescription: "What it costs."\nimage: "https://oo.example/api/uploads/${ID}/l1nk/k3y"\nimage_alt: "A clean gutter"\nsocial_title: "Clean \\"gutters\\""\nsocial_description: "Do it safely."\nsocial_image: "https://oo.example/api/uploads/${OTHER}/l1nk/k3y"\n`,
    )
    const html = toHtml('<p>Body</p>', shared)
    expect(html).toContain('<title>Gutter guide</title>')
    expect(html).toContain('<meta property="og:title" content="Clean &quot;gutters&quot;">')
    expect(html).toContain('<meta property="og:description" content="Do it safely.">')
    expect(html).toContain(`<meta property="og:image" content="https://oo.example/api/uploads/${OTHER}/l1nk/k3y">`)
    expect(html).toContain('<meta name="twitter:card" content="summary_large_image">')
    expect(html.match(/og:image/g)).toHaveLength(1)
  })

  it('leave out every field that is empty, so a draft with none is exported as before', () => {
    const empty = pageOf({ title: '', description: '' }, '  ', NO_PROPERTIES, { type: 'doc', content: [{ type: 'paragraph', content: [text('Body')] }] }, addresses.outside, addresses, 'example.com.au')
    expect(empty).toEqual({ title: '', description: '' })
    expect(toMarkdown({ type: 'doc', content: [{ type: 'paragraph', content: [text('Body')] }] }, addresses.outside, empty)).toBe('Body\n')
    expect(toHtml('<p>Body</p>', empty)).toBe('<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n</head>\n<body>\n<p>Body</p>\n</body>\n</html>\n')
  })

  it('carry the slug and excerpt alone when there is no image, and give no address without a site or a slug', () => {
    const bare = { type: 'doc', content: [{ type: 'paragraph', content: [text('Body')] }] }
    expect(pageOf(meta, 'a-slug', { ...NO_PROPERTIES, excerpt: 'Short.' }, bare, addresses.outside, addresses)).toEqual({ ...meta, slug: 'a-slug', excerpt: 'Short.' })
    expect(pageOf(meta, '', NO_PROPERTIES, doc, addresses.outside, addresses, 'example.com.au').url).toBeUndefined()
  })

  it('leave out no featured image when the writer chose none, and the writer’s own alt wins', () => {
    expect(pageOf(meta, '', { ...NO_PROPERTIES, mode: 'none' }, doc, addresses.outside, addresses).image).toBeUndefined()
    expect(pageOf(meta, '', { ...NO_PROPERTIES, alt: 'Mine' }, doc, addresses.outside, addresses).imageAlt).toBe('Mine')
  })

  it('never write an image address that would run as code', () => {
    const bad = { type: 'doc', content: [{ type: 'image', attrs: { src: 'javascript:alert(1)', alt: 'x' } }] }
    expect(pageOf(meta, '', NO_PROPERTIES, bad, addresses.outside, addresses).image).toBeUndefined()
  })
})

describe('toMarkdown with code and breaks', () => {
  const para = (...content: object[]) => ({ type: 'paragraph', content })
  const doc = (...content: object[]) => ({ type: 'doc', content })
  const code = (text: string) => ({ type: 'text', text, marks: [{ type: 'code' }] })

  it('fences inline code longer than the backticks inside, padded where a reader needs it', () => {
    for (const [inside, out] of [['a`<b>`', '`` a`<b>` ``'], ['``x', '``` ``x ```'], [' x ', '`  x  `'], ['a*b', '`a*b`']]) {
      expect(toMarkdown(doc(para(code(inside!))))).toBe(`${out}\n`)
    }
  })

  it('keeps a table row on one line when a cell holds a line break', () => {
    const cell = { type: 'tableCell', content: [para({ type: 'text', text: 'a' }, { type: 'hardBreak' }, { type: 'text', text: 'b' })] }
    expect(toMarkdown(doc({ type: 'table', content: [{ type: 'tableRow', content: [cell] }] }))).toBe('| a<br>b |\n| --- |\n')
  })

  it('writes a block with a very great number of backtick runs', () => {
    const out = toMarkdown(doc({ type: 'codeBlock', content: [{ type: 'text', text: '` '.repeat(200_000) }] }))
    expect(out.startsWith('```\n` ')).toBe(true)
  })
})
