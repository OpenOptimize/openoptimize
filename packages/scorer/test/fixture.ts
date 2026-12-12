import type { Brief, Term } from '../src/index.ts'

const term = (id: string, variants: string[], min: number, max: number, weight: number): Term => ({
  id, term: variants[0]!, variants, tier: 'essential', weight, min, max,
  uses: [min, max, 0], usedBy: 2, inHeadings: 2, signals: { prevalence: 1, headings: 0, specificity: 1, relevance: 1 },
})

export const brief: Brief = {
  schema: 1,
  builder: 'test',
  keyword: 'how to make sourdough starter',
  keywordTokens: ['sourdough', 'starter'],
  locale: { country: 'AU', language: 'en', device: 'desktop' },
  fetchedAt: '2026-12-12T00:00:00Z',
  weights: { coverage: 0.7, usage: 0.2, structure: 0.1 },
  terms: [
    term('sourdough-starter', ['sourdough starter'], 3, 6, 3),
    term('feed', ['feed', 'feeding', 'fed'], 2, 4, 2),
    term('flour', ['flour'], 2, 5, 1),
  ],
  checks: [
    { id: 'title', kind: 'keyword_in_title' },
    { id: 'intro', kind: 'keyword_in_intro' },
    { id: 'subheadings', kind: 'min_subheadings', min: 2 },
    { id: 'heading-terms', kind: 'terms_in_subheadings', min: 1 },
  ],
  words: { min: 900, max: 3000, median: 2000 },
  competitors: [
    { rank: 1, url: 'https://a.example/', domain: 'a.example', title: 'A', words: 1000, subheadings: 4, excluded: null, score: null },
    { rank: 2, url: 'https://b.example/', domain: 'b.example', title: 'B', words: 2000, subheadings: 6, excluded: null, score: null },
    { rank: 3, url: 'https://c.example/', domain: 'c.example', title: 'C', words: 0, subheadings: 0, excluded: 'Could not be read', score: null },
  ],
  questions: [],
}
