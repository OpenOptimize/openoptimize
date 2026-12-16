// @vitest-environment jsdom
import { blocksFromDoc, score, type Brief, type PMNode, type Term } from '@openoptimize/scorer'
import { Editor } from '@tiptap/react'
import { afterEach, describe, expect, it } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { TermMarks, setTerms, showTerm, termsOf, usesIn } from '../src/lib/terms'

const term = (id: string, variants: string[]): Term => ({
  id, term: variants[0]!, variants, tier: 'essential', weight: 1, min: 1, max: 3,
  uses: [1, 3, 0], usedBy: 2, inHeadings: 0, signals: { prevalence: 1, headings: 0, specificity: 1, relevance: 1 },
})
const brief: Brief = {
  schema: 1, builder: 'test', keyword: 'sourdough starter', keywordTokens: ['sourdough', 'starter'],
  locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-12T00:00:00Z',
  weights: { coverage: 0.7, usage: 0.2, structure: 0.1 },
  terms: [term('starter', ['sourdough starter']), term('feed', ['feed', 'feeding', 'fed']), term('flour', ['flour'])],
  checks: [], words: { min: 100, max: 300, median: 200 }, competitors: [], questions: [],
}

// Closed after each test: an editor left open still has its look-again timer running.
const open: Editor[] = []
afterEach(() => {
  for (const editor of open.splice(0)) editor.destroy()
})
const draft = () => {
  const editor = new Editor({
    extensions: [...draftExtensions(), TermMarks],
    content:
      '<h1>A sourdough starter</h1><p>Your <strong>sourdough <em>starter</em></strong> needs feeding.<br>Flours matter.</p>' +
      '<ul><li><p>Fed twice</p></li></ul><img src="https://example.com/a.png"><p></p>' +
      '<table><tr><th><p>Sourdough</p><p>starter</p></th><td><p>crème flour</p></td></tr></table><p>Nothing here.</p>',
  })
  open.push(editor)
  return editor
}
const written = (editor: Editor) => termsOf(editor.state).uses.map((u) => [brief.terms[u.term]!.id, editor.state.doc.textBetween(u.from, u.to, ' ')])
const classes = (editor: Editor) => [...editor.view.dom.querySelectorAll('.term')].map((e) => `${e.textContent}:${e.className.replace(/\bterm\b ?/, '')}`)

// jsdom has no layout, so nothing to scroll.
Element.prototype.scrollIntoView = () => {}

describe('terms in the draft', () => {
  it('marks nothing until asked', () => {
    const editor = draft()
    editor.view.dispatch(setTerms(editor.state.tr, { brief, status: ['ok', 'low', 'over'] }))
    expect(termsOf(editor.state).uses).toEqual([])
    expect(editor.view.dom.querySelector('.term')).toBeNull()
  })

  it('marks every use the score counts, in the words as written', () => {
    const editor = draft()
    editor.view.dispatch(setTerms(editor.state.tr, { brief, status: ['ok', 'low', 'over'], all: true }))
    expect(written(editor)).toEqual([
      ['starter', 'sourdough starter'], ['starter', 'sourdough starter'], ['feed', 'feeding'], ['flour', 'Flours'], ['feed', 'Fed'],
      ['starter', 'Sourdough starter'], ['flour', 'flour'],
    ])
    const counts = score(brief, blocksFromDoc(editor.getJSON() as PMNode)).terms.map((t) => t.count)
    expect(brief.terms.map((_, i) => termsOf(editor.state).uses.filter((u) => u.term === i).length)).toEqual(counts)
    expect(new Set(classes(editor).map((c) => c.split(':')[1]))).toEqual(new Set(['term-ok', 'term-low', 'term-over']))
  })

  it('carries marks along while typing and leaves the saved draft untouched', () => {
    const editor = draft()
    const before = JSON.stringify(editor.getJSON())
    editor.view.dispatch(setTerms(editor.state.tr, { brief, status: [], all: true }))
    expect(JSON.stringify(editor.getJSON())).toBe(before)
    editor.commands.insertContentAt(1, 'Make ')
    expect(written(editor)[0]).toEqual(['starter', 'sourdough starter'])
    editor.view.dispatch(setTerms(editor.state.tr, { uses: usesIn(editor.state.doc, brief) }))
    expect(written(editor)).toHaveLength(7)
  })

  it('looks for the terms again shortly after typing stops', async () => {
    const editor = draft()
    editor.view.dispatch(setTerms(editor.state.tr, { brief, status: [], all: true }))
    editor.commands.insertContentAt(editor.state.doc.content.size, '<p>More flour</p>')
    expect(written(editor)).toHaveLength(7)
    await new Promise((done) => setTimeout(done, 250))
    expect(written(editor)).toHaveLength(8)
  })

  it('adds a place to type after a trailing block on document edits', () => {
    const editor = new Editor({ extensions: [...draftExtensions(), TermMarks], content: '<h1>Starter</h1>' })
    open.push(editor)
    editor.view.dispatch(setTerms(editor.state.tr, { brief, all: true }))
    expect(editor.state.doc.lastChild?.type.name).toBe('heading')
    editor.view.dispatch(setTerms(editor.state.tr.insertText('My ', 1), { status: [] }))
    expect(editor.state.doc.lastChild?.type.name).toBe('paragraph')
    expect(editor.state.doc.textContent).toBe('My Starter')
  })

  it('steps through one term, wrapping round, with or without the rest shown', () => {
    const editor = draft()
    editor.view.dispatch(setTerms(editor.state.tr, { brief, status: ['ok', 'low', 'over'] }))
    expect(showTerm(editor.view, 1, 0)).toEqual({ at: 1, of: 2 })
    expect(classes(editor)).toEqual(['feeding:term-low term-focus term-current', 'Fed:term-low term-focus'])
    expect(showTerm(editor.view, 1, 1)).toEqual({ at: 2, of: 2 })
    expect(showTerm(editor.view, 1, 1)).toEqual({ at: 1, of: 2 })
    expect(showTerm(editor.view, 1, -1)).toEqual({ at: 2, of: 2 })
    expect(showTerm(editor.view, 2, 0)).toEqual({ at: 1, of: 2 })
    expect(showTerm(editor.view, null, 0)).toEqual({ at: 0, of: 0 })
    expect(editor.view.dom.querySelector('.term')).toBeNull()
  })
})
