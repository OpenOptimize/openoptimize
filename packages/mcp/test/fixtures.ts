import type { AiScoreOut, Brief, BriefSummary, Connection, Draft, DraftSaved, Publication, ScoreOut, SendAttempt } from '../src/api.ts'

export const TOKEN = 'oo_test_secret_value'
export const BASE = 'http://localhost:8000'

export const summary: BriefSummary = {
  id: 'b1',
  keyword: 'dog grooming',
  title: 'Dog grooming',
  country: 'AU',
  language: 'en',
  device: 'desktop',
  status: 'ready',
  progress: '',
  error: '',
  target: 80,
  score: 42,
  words: 900,
  created: '2026-12-01T00:00:00Z',
  updated: '2026-12-01T00:00:00Z',
}

export const brief: Brief = {
  ...summary,
  also: ['dog grooming tips'],
  pages: ['https://example.com/a'],
  found: [],
  terms: [
    { id: 't1', term: 'slicker brush', variants: ['slicker brush', 'slicker brushes'], tier: 'essential', weight: 2.5, min: 2, max: 5 },
    { id: 't2', term: 'shampoo', variants: ['shampoo'], tier: 'important', weight: 1.5, min: 1, max: 1 },
  ],
  questions: ['How often should I groom my dog?'],
  words_guide: { min: 1200, max: 1800, median: 1500 },
  facts: [
    { id: 'fact-1', text: 'Brush your dog before bathing.', sources: ['chat_gpt', 'ai_overview'], answers: 3, ticked: true },
    { id: 'fact-2', text: 'Use a dog shampoo, not a human one.', sources: ['perplexity', 'claude'], answers: 2, ticked: false },
  ],
  data: { huge: 'raw brief that should not be sent to the agent' },
}

export const scoreOut: ScoreOut = {
  brief_id: 'b1',
  score: 57,
  scorer: '1.4.0',
  words: 320,
  coverage: 0.5,
  usage: 0.6,
  structure: 0.75,
  terms: [
    { id: 't1', term: 'slicker brush', count: 0, status: 'missing', min: 2, max: 5 },
    { id: 't2', term: 'shampoo', count: 1, status: 'ok', min: 1, max: 1 },
  ],
  checks: [{ id: 'c1', label: 'Keyword in the title', fix: 'Put dog grooming in the H1.', pass: false, gain: 3 }],
  actions: [
    { id: 'a1', text: 'Use slicker brush', detail: '2 to 5 times', gain: 6.25, termId: 't1' },
    { id: 'a2', text: 'Add a subheading', detail: '', gain: 1 },
  ],
}

export type Call = { url: string; method: string; headers: Record<string, string>; body: unknown }

/** A fetch that records each request and answers from a list, one answer per call. */
export function stubFetch(answers: { status?: number; body: unknown }[]) {
  const calls: Call[] = []
  const fetchImpl = async (url: string, init?: RequestInit): Promise<Response> => {
    calls.push({
      url,
      method: init?.method ?? 'GET',
      headers: (init?.headers ?? {}) as Record<string, string>,
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined,
    })
    const answer = answers.shift()
    if (!answer) throw new Error(`Unexpected request to ${url}`)
    return new Response(JSON.stringify(answer.body), { status: answer.status ?? 200, headers: { 'Content-Type': 'application/json' } })
  }
  return { calls, fetchImpl }
}

const properties = {
  excerpt: 'How to groom a dog.',
  featured: { mode: 'first', image: null, alt: '', resolved: { id: 'u1', url: '/api/uploads/u1', alt: 'A brush' } },
  social: { title: 'Meet the groomers', description: '', image: { mode: 'chosen', image: 'u2', resolved: { id: 'u2', url: '/api/uploads/u2', alt: '' } } },
} as const

export const savedDraft: Draft = {
  doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Brush your dog.' }] }] },
  seo_title: 'Best groomers',
  description: '',
  slug: 'best-groomers',
  properties,
  revision: 4,
  score: 42,
  words: 900,
  scorer: '1.4.0',
  updated: '2026-12-01T00:00:00Z',
}

export const savedAnswer: DraftSaved = { revision: 5, slug: 'new-slug', properties, score: 44, words: 905, scorer: '1.4.0' }

export const connection: Connection = {
  id: 'c1',
  name: 'Live',
  site: { id: 's1', name: 'Main' },
  address: 'https://example.com/',
  seo_plugin: 'yoast',
  suspended: false,
  reason: '',
  post_types: [{ type: 'post', name: 'Posts' }],
  time_zone: 'Australia/Sydney',
  can_publish_live: false,
}

export const attempt = (status: SendAttempt['status']): SendAttempt => ({
  id: 'a1',
  publication_id: 'p1',
  action: 'create',
  status,
  post_status: status === 'sent' ? 'draft' : '',
  link: status === 'sent' ? 'https://example.com/?p=9' : '',
  error: status === 'failed' ? 'This site was disconnected.' : '',
  left_out: {},
  created: '2026-12-22T00:00:00Z',
  finished: status === 'sending' ? null : '2026-12-22T00:00:05Z',
})

export const publication = (status: SendAttempt['status']): Publication => ({
  id: 'p1',
  brief_id: 'b1',
  connection_id: 'c1',
  settings: { post_type: 'post', status: 'draft', date: null },
  sending: status === 'sending',
  progress: status === 'sending' ? 'Uploading the image' : '',
  conflict:
    status === 'conflict'
      ? { why: 'changed', detail: 'The post was changed in WordPress after it was last sent. Nothing was sent.', link: 'https://example.com/?p=9', keeps_versions: true, choices: [{ overwrite: 'abc' }, { as_new: true }] }
      : null,
  post: status === 'sent' ? { id: 9, status: 'draft', link: 'https://example.com/?p=9', slug: 'dog', date: null, sent_at: '2026-12-22T00:00:05Z' } : null,
  attempts: [attempt(status)],
})

const point = { answers: 4, answers_the_question: true, by: 'model' as const }
export const aiScoreOut: AiScoreOut = {
  brief_id: 'b1',
  score: 62,
  why: null,
  scorer: '0.7.0',
  weights: { coverage: 70, opening: 20, quotable: 10 },
  parts: { coverage: 0.6, opening: 0.75, quotable: 0.5 },
  checked_at: '2026-12-26T00:00:00Z',
  model: 'gemini-3.5-flash-lite',
  out_of_date: true,
  points: [
    { ...point, text: 'Trim the nails.', state: 'covered', gain: 0 },
    { ...point, text: 'Brush weekly.', state: 'contradicted', gain: 5 },
    { ...point, text: 'Use a slicker brush.', state: 'missing', gain: 12.34 },
  ],
  checks: [
    { id: 'answer', name: 'The first 100 words answer the question', found: 'Found: "Brush weekly."', fix: '', gain: 0 },
    { id: 'sections', name: 'Sections are short', found: '1 long section', fix: 'Split the long section', gain: 3.33 },
  ],
  warnings: [{ fact: 'Brush weekly.', quote: 'Brush once a year.' }],
  ranking_pages: { score: 48, pages: 5 },
}
