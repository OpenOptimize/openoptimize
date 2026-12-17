import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Brief, Result } from '@openoptimize/scorer'
import { BriefPanel } from '../src/components/BriefPanel'

const page = (headings: { level: 2 | 3; text: string }[]): Brief['competitors'][number] => ({
  rank: 1,
  url: 'https://site1.example/a',
  domain: 'site1.example',
  title: 'Page 1',
  words: 900,
  subheadings: headings.length,
  excluded: null,
  score: 60,
  headings,
})

const result: Result = {
  scorerVersion: '0.6',
  score: 55,
  coverage: 0.58,
  usage: 0.5,
  structure: 0.49,
  words: 100,
  terms: [],
  checks: [],
  actions: [],
}

const renderOutlineRow = (questions: string[], headings: { level: 2 | 3; text: string }[] = [{ level: 2, text: 'Tools' }, { level: 2, text: 'Safety' }]) => {
  const brief = {
    keyword: 'how to clean gutters',
    terms: [],
    checks: [],
    competitors: [page(headings)],
    questions,
  } as unknown as Brief
  return renderToStaticMarkup(<BriefPanel brief={brief} result={result} target={80} />)
}

describe('BriefPanel Outline row', () => {
  it('uses singular for 1 question and plural for 2 questions', () => {
    expect(renderOutlineRow(['How often should gutters be cleaned?'])).toContain('1 question · 2 headings')
    expect(renderOutlineRow(['How often should gutters be cleaned?', 'Do gutter guards work?'])).toContain('2 questions · 2 headings')
  })

  it('uses singular for 1 heading and plural for 0 questions', () => {
    expect(renderOutlineRow([], [{ level: 2, text: 'Tools' }])).toContain('0 questions · 1 heading')
  })
})
