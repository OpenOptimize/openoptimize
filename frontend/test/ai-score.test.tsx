// @vitest-environment jsdom
import { act, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AI_WEIGHTS, aiScore, readiness, score, type AiTick, type Block, type Brief } from '@openoptimize/scorer'
import { AiScoreEvidence, choiceFor, useAiCheck, useFactChoices, useIgnoredFacts, type AiControl, type ChooseFacts, type IgnoreFacts } from '../src/components/AiScore'
import { BriefPanel } from '../src/components/BriefPanel'
import { aiInputOf, aiSummary, choicesOf, outOfDate, runCheck, START_LIMIT_MS, type Choices } from '../src/lib/ai-score'
import { api, ApiError } from '../src/lib/api'
import type { AiCheck } from '../src/lib/types'
import { FACTS, TICKS } from '../e2e/mock-api'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const plain: Brief = {
  schema: 1, builder: 'test', keyword: 'how to clean gutters', keywordTokens: ['clean', 'gutters'],
  locale: { country: 'AU', language: 'en', device: 'desktop' }, fetchedAt: '2026-12-18T00:00:00Z',
  weights: { coverage: 0.65, usage: 0.1, structure: 0.25 }, terms: [], checks: [],
  words: { min: 100, max: 200, median: 150 }, competitors: [], questions: [],
}
const answers = Array.from({ length: 9 }, (_, i) => ({ id: `answer-${i}` }))
const withAi = (ai: object, brief: Brief = plain) => ({ ...brief, ai: { samples: answers, cost: 0, ...ai } }) as Brief
const brief = withAi({ facts: FACTS })
const blocks: Block[] = [{ type: 'h1', text: 'How to clean gutters' }, { type: 'p', text: 'Start at the downpipe and work along the gutter.' }]
const checked: AiCheck = { ticks: TICKS, model: 'test', revision: 3, at: '2026-12-26T00:00:00Z' }

function control(b: Brief, check: AiCheck | null, extra: Partial<AiControl> = {}, choices: Choices = {}): AiControl {
  return {
    score: aiScore(aiInputOf(b, check, choices), blocks), check, pages: null, weights: AI_WEIGHTS, stale: false,
    progress: null, error: '', choiceError: '', choices, ignored: [], canRebuild: true, run: () => {}, choose: () => {}, ...extra,
  }
}
const show = (b: Brief, c: AiControl) => renderToStaticMarkup(<AiScoreEvidence brief={b} control={c} tips={readiness(b, blocks)} />)

describe('the AI search score', () => {
  it('tells the scorer which product a fact is about', () => {
    const facts = [{ text: 'Acme A1: 4K resolution.', samples: ['a'], about: 'Acme A1' }, { text: 'Clean the lens.', samples: ['a'] }]
    expect(aiInputOf({ keyword: 'best garden camera', ai: { facts } } as unknown as Brief, null, {} as Choices).facts).toEqual(facts)
  })
  it('shows the score, its three parts and what each open point is worth', () => {
    const c = control(brief, checked)
    const html = show(brief, c)
    expect(html).toContain(`AI search score ${c.score!.score} of 100`)
    for (const part of ['Facts covered', 'Answer up front', 'Clear and quotable']) expect(html).toContain(part)
    for (const f of FACTS) expect(html).toContain(f.text)
    expect(html).toContain('answers the question')
    expect(html).toMatch(/\+\d/)
  })

  it('keeps the score and points when a fact is ignored, and lists it apart with a way back', () => {
    const before = control(brief, checked, { ignore: () => {} })
    const lead = before.score!.points.find((p) => p.gain > 0)!
    const after = control(brief, checked, { ignore: () => {}, ignored: [lead.facts[0]!] })
    expect(after.score).toEqual(before.score)
    const list = (html: string, name: string) => new RegExp(`<ul[^>]*aria-label="${name}">(.*?)</ul>`).exec(html)?.[1] ?? ''
    const html = show(brief, after)
    expect(html).toContain(`AI search score ${before.score!.score} of 100`)
    expect(list(html, 'Facts to cover')).not.toContain(lead.lead)
    expect(list(html, 'Facts skipped')).toContain(lead.lead)
    expect(list(html, 'Facts skipped')).toContain('Bring back')
    expect(html).toContain('They still count in the score as not covered.')
    expect(list(show(brief, before), 'Facts to cover')).toContain(lead.lead)
    expect(show(brief, before)).not.toContain('Facts skipped')
  })

  it('shows an ignored fact the draft covers with the covered ones', () => {
    const c = control(brief, checked)
    const covered = c.score!.points.find((p) => p.state === 'covered')!
    expect(show(brief, { ...c, ignored: covered.facts })).not.toContain('Facts skipped')
  })

  it('shows ignored facts, with no button, to someone who cannot change them', () => {
    const open = control(brief, checked).score!.points.find((p) => p.gain > 0)!
    const html = show(brief, control(brief, checked, { choose: undefined, ignored: open.facts }))
    expect(html).toContain('Facts skipped')
    expect(html).not.toMatch(/Bring back|>Skip</)
  })

  it('stops suggesting an ignored fact in the panel row', () => {
    const { score: ai } = control(brief, checked)
    const calm = { ...ai!, warnings: [] }
    const count = (ignored: string[]) => parseInt(aiSummary(calm, null, ignored), 10)
    expect(count(calm.points.find((p) => p.gain > 0)!.facts)).toBe(count([]) - 1)
  })

  it('warns, above the parts, of a line AI answers disagree with', () => {
    const html = show(brief, control(brief, checked))
    expect(html).toContain('You say</span> “Start at the downpipe')
    expect(html.indexOf('You say</span> “Start')).toBeLessThan(html.indexOf('Answer up front'))
    expect(html).toContain('Find out which is right')
  })

  it('shows the ranking pages’ average only once enough of them are checked', () => {
    const page = { url: 'https://a.example/', coverage: 0.5, opening: 0.5, quotable: 0.5 }
    expect(show(brief, control(brief, checked, { pages: [page, page, page] }))).toContain('Ranking pages average 50, from 3 of them.')
    expect(show(brief, control(brief, checked, { pages: [page, page] }))).not.toContain('Ranking pages average')
  })

  it('gives no number before a check, and says what a check does and costs', () => {
    const html = show(brief, control(brief, null))
    expect(html).not.toContain('of 100')
    expect(html).toContain('Check the draft')
    expect(html).toContain('US cents')
    expect(html).toContain('Google’s Gemini')
  })

  it('says when the ticks are from an earlier version', () => {
    expect(show(brief, control(brief, checked, { stale: true }))).toContain('The ticks are from an earlier version of this draft.')
    const input = aiInputOf(brief, checked, {})
    expect(outOfDate(input, checked, 3, false)).toBe(false)
    expect(outOfDate(input, checked, 4, false)).toBe(true)
    expect(outOfDate(input, checked, 3, true)).toBe(true)
    // A rebuild brought in a fact nobody has looked for.
    const { [FACTS[0]!.text]: _gone, ...rest } = TICKS as Record<string, AiTick>
    expect(outOfDate(input, { ...checked, ticks: rest }, 3, false)).toBe(true)
    expect(outOfDate(input, null, 3, true)).toBe(false)
  })

  it('says why there is no score, and never offers a check that could not give one', () => {
    const few = withAi({ facts: FACTS.slice(0, 2) })
    const html = show(few, control(few, null))
    expect(html).toContain('too little for a fair score')
    expect(html).toContain(FACTS[0]!.text)
    expect(html).not.toContain('Check the draft')
    expect(show(plain, control(plain, null))).toContain('built before AI answers were collected')
    const none = withAi({ facts: [] })
    expect(show(none, control(none, null))).toContain('No two AI answers said the same thing')
    const silent = withAi({ facts: [], samples: [] })
    expect(show(silent, control(silent, null))).toContain('No AI answers came back')
    const french = withAi({ facts: FACTS }, { ...plain, locale: { ...plain.locale, language: 'fr' } })
    expect(show(french, control(french, null))).toContain('English only')
  })

  it('names an engine that gave no answer', () => {
    const b = withAi({ facts: FACTS, failed: [{ id: 'chat_gpt-1', error: 'x' }] })
    expect(show(b, control(b, checked))).toContain('ChatGPT gave no usable answer')
  })

  it('shows the ticks but no way to change them, or to check, where it can only be seen', () => {
    const html = show(brief, control(brief, checked, { run: undefined, choose: undefined }))
    expect(html.match(/disabled=""/g)).toHaveLength(FACTS.length)
    expect(html).toContain('You can see the ticks but not change them')
    expect(html).not.toContain('<button')
  })

  it('never promises a ranking or a citation', () => {
    expect(show(brief, control(brief, checked))).toContain('does not promise a ranking or a citation')
  })

  it('sits in the panel and leaves the content score as it was', () => {
    expect(score(brief, blocks)).toEqual(score(plain, blocks))
    const c = control(brief, checked)
    const html = renderToStaticMarkup(<BriefPanel brief={brief} result={score(brief, blocks)} readiness={readiness(brief, blocks)} ai={c} target={80} />)
    expect(html).toContain(`aria-label="AI search score: ${c.score!.score} of 100. 1 line disagrees with AI answers"`)
    expect(renderToStaticMarkup(<BriefPanel brief={brief} result={score(brief, blocks)} target={80} />)).not.toContain('AI search score')
  })

  it('names both cards the same way', () => {
    const result = score(brief, blocks)
    const html = renderToStaticMarkup(<BriefPanel brief={brief} result={result} ai={control(brief, checked)} target={80} />)
    expect(html).toContain(`aria-label="Content score: ${result.score} of 100. ${80 - result.score} to reach 80"`)
  })

  it('asks for a new check only where one can be run and would give a score', () => {
    const card = (b: Brief, c: AiControl) => renderToStaticMarkup(<BriefPanel brief={b} result={score(b, blocks)} ai={c} target={80} />)
    expect(card(brief, control(brief, checked, { stale: true }))).toContain('Needs a new check')
    // A share link cannot run a check, so it keeps what the last one found.
    const seen = card(brief, control(brief, checked, { stale: true, run: undefined }))
    expect(seen).not.toContain('Needs a new check')
    expect(seen).toContain('1 line disagrees with AI answers')
    const few = withAi({ facts: FACTS.slice(0, 2) })
    const html = card(few, control(few, checked, { stale: true }))
    expect(html).not.toContain('Needs a new check')
    expect(html).toContain('Too few facts to score')
  })

  it('sums itself up in a few words', () => {
    expect(aiSummary(control(brief, null).score!, null)).toBe('Not checked yet')
    const calm = { ...checked, ticks: Object.fromEntries(FACTS.map((f) => [f.text, { label: 'covered', quotes: [] }])) as AiCheck['ticks'] }
    const ai = control(brief, calm).score!
    expect(aiSummary(ai, null)).toBe(`${ai.checks.filter((c) => c.fix).length} suggestions`)
  })
})

describe('the writer’s own ticks', () => {
  it('overrule the check both ways, and are taken back when they only repeat it', () => {
    const point = (text: string, choices = {}) => control(brief, checked, {}, choices).score!.points.find((p) => p.facts.includes(text))!
    const covered = point(FACTS[5]!.text)
    const missing = point(FACTS[4]!.text)
    expect(covered.state).toBe('covered')
    expect(choiceFor(covered, false, checked)).toBe('missing')
    expect(choiceFor(missing, true, checked)).toBe('covered')
    expect(choiceFor(point(FACTS[4]!.text, choicesOf([FACTS[4]!.text])), false, checked)).toBeNull()
    // Ticking back what was unticked leaves it to the check again.
    const unticked = choicesOf([], [FACTS[5]!.text])
    expect(choiceFor(point(FACTS[5]!.text, unticked), true, checked, unticked)).toBeNull()
    // Unless facts are pasted in: the check's label may not count then, so the tick is recorded.
    expect(choiceFor(point(FACTS[5]!.text, unticked), true, checked, unticked, true)).toBe('covered')
    expect(point(FACTS[5]!.text, choicesOf([], [FACTS[5]!.text]))).toMatchObject({ state: 'missing', by: 'writer' })
  })
})

let root: ReturnType<typeof createRoot> | null = null
afterEach(() => { act(() => root?.unmount()); root = null; document.body.innerHTML = ''; vi.restoreAllMocks() })
async function hook<T>(use: () => T) {
  const seen: { now: T | null } = { now: null }
  function Probe() {
    const value = use()
    useEffect(() => { seen.now = value })
    return null
  }
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root!.render(<Probe />))
  return seen as { now: T }
}

describe('saving ticks', () => {
  const none = {}
  it('sends them one after another, in order, and shows the answer to the last', async () => {
    const sent: [string[], string | null][] = []
    const waiting: (() => void)[] = []
    let ticked: string[] = []
    const send: ChooseFacts = (facts, choice) => {
      sent.push([facts, choice])
      return new Promise((resolve) => waiting.push(() => {
        ticked = [...ticked.filter((f) => !facts.includes(f)), ...(choice === 'covered' ? facts : [])]
        resolve({ facts_ticked: ticked, facts_missing: [] })
      }))
    }
    const seen = await hook(() => useFactChoices(none, send, choicesOf))
    await act(async () => { seen.now.choose!(['A', 'A2'], 'covered'); seen.now.choose!(['A', 'A2'], null); seen.now.choose!(['B'], 'covered') })
    expect(seen.now.choices).toEqual({ B: 'covered' })
    expect(sent).toEqual([[['A', 'A2'], 'covered']])
    for (let i = 0; i < 3; i++) await act(async () => { waiting.shift()!() })
    expect(sent).toHaveLength(3)
    expect(seen.now.choices).toEqual({ B: 'covered' })
  })

  it('holds up leaving until they are sent, and sends no more once the person agrees to lose them', async () => {
    const waiting: (() => void)[] = []
    const send = vi.fn(() => new Promise<{ facts_ticked: string[]; facts_missing: string[] }>((resolve) => waiting.push(() => resolve({ facts_ticked: [], facts_missing: [] }))))
    const seen = await hook(() => useFactChoices(none, send, choicesOf))
    expect(seen.now.saver.pending()).toBe(false)
    await act(async () => { seen.now.choose!(['A'], 'covered'); seen.now.choose!(['B'], 'covered') })
    expect(seen.now.saver.pending()).toBe(true)
    seen.now.saver.discard()
    await act(async () => { waiting.shift()!() })
    expect(send).toHaveBeenCalledTimes(1)
    expect(seen.now.saver.pending()).toBe(false)
  })

  it('still asks before leaving after a tick failed to save, until the next tick', async () => {
    let fail = true
    const send: ChooseFacts = async () => { if (fail) throw new Error('offline'); return { facts_ticked: ['A'], facts_missing: [] } }
    const seen = await hook(() => useFactChoices(none, send, choicesOf))
    await act(async () => { seen.now.choose!(['A'], 'covered') })
    await act(async () => { await seen.now.saver.settle() })
    expect(seen.now.error).not.toBe('')
    expect(seen.now.saver.pending()).toBe(true)
    fail = false
    await act(async () => { seen.now.choose!(['A'], 'covered') })
    await act(async () => { await seen.now.saver.settle() })
    expect(seen.now.saver.pending()).toBe(false)
  })

  it('puts back what the server last said when one fails', async () => {
    const send: ChooseFacts = async (facts) => {
      if (facts[0] === 'B') throw new ApiError(403, 'This link is view only')
      return { facts_ticked: ['A'], facts_missing: [] }
    }
    const seen = await hook(() => useFactChoices(none, send, choicesOf))
    await act(async () => { seen.now.choose!(['A'], 'covered') })
    await act(async () => { seen.now.choose!(['B'], 'covered') })
    expect(seen.now.choices).toEqual({ A: 'covered' })
    expect(seen.now.error).toBe('This link is view only')
  })

  it('sets facts aside and brings them back, and puts back what was saved when one fails', async () => {
    let saved: string[] = []
    const send: IgnoreFacts = async (facts, ignored) => {
      if (facts[0] === 'B') throw new ApiError(403, 'This link is view only')
      saved = [...saved.filter((f) => !facts.includes(f)), ...(ignored ? facts : [])]
      return { facts_ignored: saved }
    }
    const seen = await hook(() => useIgnoredFacts(saved, send))
    await act(async () => { seen.now.ignore!(['A', 'A2'], true) })
    expect(seen.now.ignored).toEqual(['A', 'A2'])
    await act(async () => { seen.now.ignore!(['B'], true) })
    expect(seen.now.ignored).toEqual(['A', 'A2'])
    expect(seen.now.error).toBe('This link is view only')
    await act(async () => { seen.now.ignore!(['A', 'A2'], false) })
    expect(seen.now.ignored).toEqual([])
  })

  it('cannot change one without a way to save', async () => {
    expect((await hook(() => useFactChoices(none, undefined, choicesOf))).now.choose).toBeUndefined()
  })
})

describe('running a check', () => {
  const GIVEN = { check: null, pages: null, weights: { coverage: 70, opening: 20, quotable: 10 } }
  const job = (status: string, more = {}) => ({ id: 'j', status, progress: '', checked: false, error: '', ...more })
  const at = { t: 0 }
  const wait = async (ms: number) => { at.t += ms }

  it('shows the draft’s result as soon as it is in, before the ranking pages are done', async () => {
    const states = [job('running', { checked: true }), job('done', { checked: true })]
    vi.spyOn(api, 'post').mockResolvedValue(job('running'))
    vi.spyOn(api, 'get').mockImplementation((async (path: string) => (path.includes('/check/') ? states.shift() : { data: brief, draft: { ai_check: checked }, ai_pages: null, ai_weights: GIVEN.weights })) as never)
    const onDraft = vi.fn()
    expect(await runCheck('b', 3, () => {}, onDraft, new AbortController().signal, wait)).toMatchObject({ check: checked, pages: null })
    expect(onDraft).toHaveBeenCalledTimes(1)
  })

  it('says what went wrong, and that the worker may not be running', async () => {
    vi.spyOn(api, 'post').mockResolvedValue(job('failed', { error: 'No key.' }))
    await expect(runCheck('b', 3, () => {}, () => {}, new AbortController().signal, wait)).rejects.toThrow('No key.')
    vi.spyOn(api, 'post').mockResolvedValue(job('queued'))
    vi.spyOn(api, 'get').mockResolvedValue(job('queued') as never)
    at.t = 0
    await expect(runCheck('b', 3, () => {}, () => {}, new AbortController().signal, wait, () => at.t)).rejects.toThrow('background worker')
    expect(at.t).toBe(START_LIMIT_MS)
  })

  it('does not check, or spend, when the draft could not be saved', async () => {
    const post = vi.spyOn(api, 'post')
    const seen = await hook(() => useAiCheck(brief, GIVEN, 'b', async () => null))
    await act(async () => { seen.now.run!() })
    expect(post).not.toHaveBeenCalled()
    expect(seen.now.error).toContain('not saved yet')
    expect(seen.now.progress).toBeNull()
  })

  it('starts one check however often the button is pressed', async () => {
    const post = vi.spyOn(api, 'post').mockReturnValue(new Promise(() => {}))
    const seen = await hook(() => useAiCheck(brief, GIVEN, 'b', async () => 3))
    await act(async () => { seen.now.run!(); seen.now.run!() })
    expect(post).toHaveBeenCalledTimes(1)
  })

  it('starts none once the screen has closed, even if the draft was still saving', async () => {
    const post = vi.spyOn(api, 'post')
    let saved = (_: number) => {}
    const seen = await hook(() => useAiCheck(brief, GIVEN, 'b', () => new Promise<number>((resolve) => { saved = resolve })))
    await act(async () => { seen.now.run!() })
    act(() => root!.unmount())
    root = null
    await act(async () => saved(3))
    expect(post).not.toHaveBeenCalled()
  })

  it('shows nothing for a brief that was rebuilt with other facts meanwhile', async () => {
    vi.spyOn(api, 'post').mockResolvedValue(job('done', { checked: true }))
    vi.spyOn(api, 'get').mockResolvedValue({ data: withAi({ facts: FACTS.slice(1) }), draft: { ai_check: checked }, ai_pages: null, ai_weights: GIVEN.weights } as never)
    const seen = await hook(() => useAiCheck(brief, GIVEN, 'b', async () => 3))
    await act(async () => { seen.now.run!() })
    expect(seen.now.error).toContain('rebuilt somewhere else')
    expect(seen.now.check).toBeNull()
  })

  it('takes the split of now, and keeps its result when an older answer about the brief arrives', async () => {
    vi.spyOn(api, 'post').mockResolvedValue(job('done', { checked: true }))
    const weights = { coverage: 60, opening: 20, quotable: 20 }
    vi.spyOn(api, 'get').mockResolvedValue({ data: brief, draft: { ai_check: checked }, ai_pages: null, ai_weights: weights } as never)
    let given = GIVEN
    let again = () => {}
    const seen = await hook(() => {
      const [, set] = useState(0)
      again = () => set((n) => n + 1)
      return useAiCheck(brief, given, 'b', async () => 3)
    })
    await act(async () => { seen.now.run!() })
    expect(seen.now).toMatchObject({ check: checked, weights })
    given = { ...GIVEN, pages: [] as never }
    await act(async () => again())
    expect(seen.now.check).toEqual(checked)
  })
})
