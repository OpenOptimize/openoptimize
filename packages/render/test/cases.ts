// A draft for each entry the spike checked in the block editor, by the entry's name.
import { a, br, code, h, hr, img, li, ol, p, quote, t, table, td, th, ul, up, type J } from './nodes.ts'

const link = a('https://example.com/')

export const CASES: Record<string, J> = {
  paragraph: p('A plain paragraph.'),
  marks: p('Plain ', t('bold', 'bold'), ' ', t('italic', 'italic'), ' ', t('strike', 'strike'), ' ', t('highlight', 'highlight'), ' ', t('code', 'code'), ' ', t('underline', 'underline'), ' ', t('link', a('https://example.com/a?b=1&c=2'))),
  'nested-marks': p(t('bold italic', 'bold', 'italic'), ' and ', t('bold link', link, 'bold')),
  'hard-break': p('line one', br, 'line two'),
  escaping: p('Less < more > and & and "quotes"'),
  'heading-1': h(1, 'One'),
  'heading-2': h(2, 'Two'),
  'heading-3': h(3, 'See ', t('this', link)),
  'heading-4': h(4, 'Four'),
  'heading-5': h(5, 'Five'),
  'heading-6': h(6, 'Six'),
  'bulleted-list': ul(li(p('One')), li(p('Two'), ul(li(p('Nested'))))),
  'numbered-list': ol({}, li(p('First')), li(p('Second'))),
  'numbered-list-start': ol({ start: 3 }, li(p('Third'))),
  'numbered-in-bulleted': ul(li(p('Steps'), ol({}, li(p('Do this'))))),
  'list-item-break': ul(li(p('Line one', br, 'line two'))),
  quote: quote(p('Quoted words.')),
  'quote-with-list': quote(p('Said'), ul(li(p('point')))),
  'code-block': code('if (a < b) {\n  go()\n}', 'js'),
  'dividing-line': hr,
  'table-header-row': table([th('Plan'), th('Price')], [td('Basic'), td('$10')]),
  'table-no-header': table([td('A'), td('B')]),
  'table-header-column': table([th(''), th('Price')], [th('Basic'), td('$10')]),
  'table-merged-and-marks': table([th('Merged', { colspan: 2 })], [td(p('A', br, 'two lines')), td(p(t('B', 'bold')))]),
  'image-caption': up({ alt: 'Pricing table for three plans', caption: 'Prices as of December 2026' }),
  'image-no-caption': up({ alt: 'Pricing table' }),
  'image-width-center': up({ alt: 'Pricing', width: 50, align: 'center' }),
  'image-width-left': up({ alt: 'Pricing', width: 40, align: 'left' }),
  'image-width-right-caption': up({ alt: 'Pricing', width: 30, align: 'right', caption: 'Cap' }),
  // The spike's caption has marks. A draft's caption is plain words, so the test swaps those out.
  'image-escaping': up({ alt: 'A "quoted" & <odd> alt', caption: 'Caption with emphasis & a link' }),
  'image-outside': img({ src: 'https://images.example.org/photo.jpg', alt: 'Hot-linked' }),
}
