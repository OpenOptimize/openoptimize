import { describe, expect, it } from 'vitest'
import { markdownToBlocks, plainText } from '../src/markdown.ts'

describe('markdownToBlocks', () => {
  it('reads headings, paragraphs, lists, quotes and images in order', () => {
    const md = [
      '# Dog grooming at home',
      '',
      'Grooming your dog keeps its coat healthy.',
      'It also lets you check for ticks.',
      '',
      '## What you need',
      '',
      '- A slicker brush',
      '* Dog shampoo',
      '+ Nail clippers',
      '1. Brush first',
      '2) Then bathe',
      '',
      '### Tips',
      '#### Smaller tips',
      '',
      '> Go slowly the first time.',
      '> Reward calm behaviour.',
      '',
      '![A dog in a bath](bath.jpg)',
      '',
      'Last paragraph.',
    ].join('\n')
    expect(markdownToBlocks(md)).toEqual([
      { type: 'h1', text: 'Dog grooming at home' },
      { type: 'p', text: 'Grooming your dog keeps its coat healthy. It also lets you check for ticks.' },
      { type: 'h2', text: 'What you need' },
      { type: 'li', text: 'A slicker brush' },
      { type: 'li', text: 'Dog shampoo' },
      { type: 'li', text: 'Nail clippers' },
      { type: 'li', text: 'Brush first' },
      { type: 'li', text: 'Then bathe' },
      { type: 'h3', text: 'Tips' },
      { type: 'h3', text: 'Smaller tips' },
      { type: 'quote', text: 'Go slowly the first time. Reward calm behaviour.' },
      { type: 'image', text: '' },
      { type: 'p', text: 'Last paragraph.' },
    ])
  })

  it('counts an image inside a paragraph and keeps the words around it', () => {
    expect(markdownToBlocks('Before ![x](a.png) after.')).toEqual([
      { type: 'p', text: 'Before after.' },
      { type: 'image', text: '' },
    ])
  })

  it('carries indented lines on a list item and starts a paragraph after a blank line', () => {
    expect(markdownToBlocks('- First item\n  carries on\n\nA paragraph.')).toEqual([
      { type: 'li', text: 'First item carries on' },
      { type: 'p', text: 'A paragraph.' },
    ])
  })

  it('splits a quote at a blank quote line', () => {
    expect(markdownToBlocks('> One\n>\n> Two')).toEqual([
      { type: 'quote', text: 'One' },
      { type: 'quote', text: 'Two' },
    ])
  })

  it('keeps fenced code as other, skips rules and reads table cells as other', () => {
    const md = ['```ts', 'const a = 1', '```', '', '---', '', '| Breed | Coat |', '| --- | :---: |', '| Poodle | Curly |'].join('\n')
    expect(markdownToBlocks(md)).toEqual([
      { type: 'other', text: 'const a = 1' },
      { type: 'other', text: 'Breed' },
      { type: 'other', text: 'Coat' },
      { type: 'other', text: 'Poodle' },
      { type: 'other', text: 'Curly' },
    ])
  })

  it('drops task boxes and closing hashes, and handles Windows line ends', () => {
    expect(markdownToBlocks('## Steps ##\r\n\r\n- [x] Done\r\n- [ ] To do')).toEqual([
      { type: 'h2', text: 'Steps' },
      { type: 'li', text: 'Done' },
      { type: 'li', text: 'To do' },
    ])
  })

  it('returns nothing for an empty draft', () => {
    expect(markdownToBlocks('')).toEqual([])
    expect(markdownToBlocks('\n\n  \n')).toEqual([])
  })
})

describe('plainText', () => {
  it('removes inline markup but keeps the words', () => {
    expect(plainText('A **bold** and _soft_ [link](https://example.com) with `code`')).toBe('A bold and soft link with code')
  })

  it('leaves underscores and stars inside words alone', () => {
    expect(plainText('snake_case_name and 2*3*4')).toBe('snake_case_name and 2*3*4')
  })
})
