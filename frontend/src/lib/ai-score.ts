// What the AI search score is worked out from (decision 0074), and the check that has a small model
// label the facts (decision 0077). The scorer matches and adds up; nothing here does either.
import type { AiChoice, AiInput, AiScore, AiWeights, Brief, Readiness } from '@openoptimize/scorer'
import { api } from './api'
import type { AiCheck, AiPage, BriefFull } from './types'

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

/** The writer's own say on each fact, by its text. */
export type Choices = Record<string, AiChoice>

export function choicesOf(ticked: string[] = [], missing: string[] = []): Choices {
  return { ...Object.fromEntries(missing.map((f) => [f, 'missing' as const])), ...Object.fromEntries(ticked.map((f) => [f, 'covered' as const])) }
}

/** The texts of the facts a brief keeps from AI answers. */
export function factTexts(brief: Brief | undefined): string[] {
  const ai = (brief as (Brief & { ai?: unknown }) | undefined)?.ai
  const facts = isRecord(ai) && Array.isArray(ai.facts) ? ai.facts : []
  return facts.flatMap((f: unknown) => (isRecord(f) && typeof f.text === 'string' ? [f.text] : []))
}

/** The scorer's input for a brief, as the server gives it. The brief keeps the AI answers beside what the content score reads. */
export function aiInputOf(brief: Brief, check: AiCheck | null, choices: Choices, weights?: AiWeights): AiInput {
  const kept = (brief as Brief & { ai?: unknown }).ai
  const ai = isRecord(kept) ? kept : {}
  const facts = (Array.isArray(ai.facts) ? ai.facts : []).flatMap((f: unknown) =>
    isRecord(f) && typeof f.text === 'string' && f.text ? [{ text: f.text, samples: Array.isArray(f.samples) ? f.samples.filter((s): s is string => typeof s === 'string') : [], ...(typeof f.about === 'string' ? { about: f.about } : {}) }] : [],
  )
  return { keyword: brief.keyword, language: brief.locale?.language, facts, answers: Array.isArray(ai.samples) ? ai.samples.length : 0, ticks: check?.ticks ?? null, choices, weights }
}

/** Whether the ticks are from an earlier version: the draft was written in since, or a rebuild added a fact nobody has looked for. */
export function outOfDate(input: AiInput, check: AiCheck | null, revision: number, unsaved: boolean): boolean {
  return check !== null && (unsaved || check.revision !== revision || input.facts.some((f) => !Object.hasOwn(check.ticks, f.text)))
}

/** Whether a point was set aside. One fact of it is enough, as with a tick. */
export const isIgnored = (p: { facts: string[] }, ignored: string[]) => p.facts.some((f) => ignored.includes(f))

/** The panel row's line under "AI search score". Facts set aside are no longer suggested. */
export function aiSummary(ai: AiScore, tips: Readiness | null, ignored: string[] = []): string {
  if (ai.why === 'unchecked') return 'Not checked yet'
  if (ai.why === 'language') return 'English only for now'
  if (ai.why === 'no_facts') return 'No facts for this brief'
  if (ai.why === 'few_facts') return 'Too few facts to score'
  if (ai.warnings.length) return `${ai.warnings.length} ${ai.warnings.length === 1 ? 'line disagrees' : 'lines disagree'} with AI answers`
  const open = ai.points.filter((p) => p.gain > 0 && !isIgnored(p, ignored)).length + ai.checks.filter((c) => c.fix).length + (tips?.checks.filter((c) => !c.pass).length ?? 0)
  return open ? `${open} ${open === 1 ? 'suggestion' : 'suggestions'}` : 'Nothing to change'
}

type CheckJob = { id: string; status: 'queued' | 'running' | 'done' | 'failed'; progress: string; checked: boolean; error: string }

export const POLL_MS = 1000
/** Long enough for a busy worker to reach it; one that is not running never will. */
export const START_LIMIT_MS = 60_000
/** Long enough for a lost attempt to be put back and tried again. */
export const TIME_LIMIT_MS = 300_000

/** What a check has saved so far: the draft's labels first, then the ranking pages'. With it come the
 *  split and the facts the server has now, as both can change while a draft is open. */
export type Checked = { check: AiCheck | null; pages: AiPage[] | null; weights: AiWeights; facts: string[] }

/**
 * Checks the saved draft and gives back what was saved, calling `onDraft` as soon as the draft's own
 * result is in. It costs money, so it only ever runs from a press of the button; `api.post` asks first
 * when it could go over the month's budget.
 */
export async function runCheck(
  briefId: string,
  revision: number,
  onProgress: (text: string) => void,
  onDraft: (saved: Checked) => void,
  signal: AbortSignal,
  wait: (ms: number) => Promise<void> = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  now: () => number = Date.now,
): Promise<Checked | null> {
  const read = async (): Promise<Checked> => {
    const brief = await api.get<BriefFull>(`/briefs/${briefId}`)
    return { check: brief.draft.ai_check ?? null, pages: brief.ai_pages, weights: brief.ai_weights, facts: factTexts(brief.data ?? undefined) }
  }
  let job = await api.post<CheckJob>(`/briefs/${briefId}/draft/check`, { revision })
  const started = now()
  let shown = false
  while (job.status === 'queued' || job.status === 'running') {
    if (signal.aborted) return null
    const waited = now() - started
    if (job.status === 'queued' && waited >= START_LIMIT_MS) throw new Error('The check hasn’t started. Check that the background worker is running, then try again.')
    if (waited >= TIME_LIMIT_MS) throw new Error('The check is taking too long. Try again in a few minutes.')
    onProgress(job.status === 'queued' ? 'Waiting to start…' : `${job.progress || 'Checking the draft'}…`)
    if (job.checked && !shown) {
      shown = true
      const saved = await read()
      if (!signal.aborted) onDraft(saved)
    }
    await wait(POLL_MS)
    job = await api.get<CheckJob>(`/briefs/${briefId}/draft/check/${job.id}`)
  }
  if (job.status === 'failed' && !job.checked) throw new Error(job.error || 'We couldn’t check the draft. Try again in a minute.')
  return read()
}
