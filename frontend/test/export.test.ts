import { describe, expect, it } from 'vitest'
import { fileName, toHtml, toMarkdown, safeLink } from '../src/lib/export'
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
      '<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n<title>Tom &amp; Jerry &lt;3</title>\n<meta name="description" content="Say &quot;hi&quot;">\n</head>\n<body>\n<p>Body <img src="https://oo.example/api/uploads/a.png/l1nk/k3y"></p>\n</body>\n</html>\n',
    )
    expect(toHtml('<p>x</p>', { title: '', description: '' })).not.toContain('<title>')
  })
})
