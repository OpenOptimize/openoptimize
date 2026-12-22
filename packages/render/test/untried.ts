// What a draft can hold that the spike never tried. Each was opened in WordPress 7.2's block
// editor for #261: valid, with no warning (decision 0066). The snapshots keep that markup.
import { a, br, code, h, hr, img, li, ol, p, quote, t, table, td, th, ul, up, type J } from './nodes.ts'

export const UNTRIED: Record<string, J[]> = {
  'merged both ways': [table([td('A', { colspan: 2, rowspan: 2 }), td('B')], [td('C')])],
  'header cell reaching down': [table([th('A', { rowspan: 2 }), th('B')], [td('C')])],
  'cell alignment': [table([th('A', { align: 'right' })], [th('B', { align: 'center' })])],
  'only a header row': [table([th('A'), th('B')])],
  'empty cells': [table([td(''), td('')])],
  'cell with several blocks': [table([td([p('One'), p('Two'), ul(li(p('point')), li(p('next'), ol({ start: 4 }, li(p('deep')))))]), td([code('a\nb'), quote(p('said')), hr, h(3, 'Head'), up({ alt: 'In a cell' })])])],
  'table in a cell': [table([td([p('Outer'), table([td('Inner')])])])],
  'image title': [up({ alt: 'x', title: 'Hover', width: 50, align: 'center' })],
  'outside image with size and place': [img({ src: 'https://images.example.org/a.png', alt: '', width: 50, align: 'left', caption: 'From elsewhere' })],
  'lettered list': [ol({ type: 'a', start: 3 }, li(p('x'))), ol({ type: 'I' }, li(p('y')))],
  'empty list item': [ul(li({ type: 'paragraph' }), li(p('x')))],
  'list item with several paragraphs': [ul(li(p('One'), p('Two'), h(3, 'Three')), li(p('Next')))],
  'list item with an image, code and a quote': [ul(li(p('One'), up({ alt: 'Pic' }), code('x'), quote(p('q'))), li(up({ alt: 'Alone' })), li(p('Two')))],
  'image deep in a nested list': [ul(li(p('One'), ul(li(p('Deep'), up({ alt: 'Pic' }))))), p('After')],
  'two lists in one item': [ul(li(p('One'), ul(li(p('a'))), ol({}, li(p('b'))), p('Late words')))],
  'three levels': [ul(li(p('1'), ol({}, li(p('2'), ul(li(p('3')))))))],
  'everything in a quote': [quote(h(3, 'Head'), code('x'), hr, up({ alt: 'Pic' }), table([td('A')]), quote(p('Inner')))],
  'one link over two styles': [p(t('see ', a('/pricing')), t('this', a('/pricing'), 'bold', 'italic'), t(' page', a('/pricing'), 'bold'), '.')],
  'marked break': [p(t('one', 'bold'), { ...br, marks: [{ type: 'bold' }] }, t('two', 'bold'))],
  'empty blocks': [{ type: 'paragraph' }, p('  '), h(2), quote({ type: 'paragraph' }), code(''), p('Words'), { type: 'paragraph' }],
  shortcode: [p('[gallery ids="1"] and [[x]]'), h(2, '[audio]'), code('[video]'), up({ alt: '[gallery]', caption: '[gallery]' }), table([td('[gallery]')]), ul(li(p('[gallery]')))],
  'address alone': [p('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1'), code('x\n  https://www.youtube.com/watch?v=dQw4w9WgXcQ\ny'), p(t('https:'), t('//www.youtube.com/watch?v=dQw4w9WgXcQ')), p('https://a.example/x\u00a0y.mp4'), p('https://a.example/x\u2003y.mp4'), code('https://a.example/x\ufeffy.mp4')],
  'looks like markup': [
    p('</p><!-- /wp:paragraph --><!-- wp:html --><script>alert(1)</script><!-- /wp:html -->'),
    h(2, '--> <!-- wp:shortcode -->[x]<!--more--><!--nextpage-->'),
    code('</code></pre><!-- /wp:code --><img src=x onerror=alert(1)>'),
    ul(li(p('</li><!-- /wp:list-item --><script>1</script>'))),
    table([td('</td></table><script>1</script>')]),
    quote(p('</blockquote><!-- /wp:quote -->')),
    up({ alt: '"><script>alert(1)</script><!-- wp:html -->', title: '" onload="alert(1)', caption: '</figcaption></figure><!-- /wp:image --><script>1</script>' }),
    p(t('x', a('https://example.com/"onclick="alert(1)<!-- wp:html -->'))),
    p('&lt;script&gt; &amp;amp; &#91; \u00a0 emoji 🎉 é'),
  ],
}
