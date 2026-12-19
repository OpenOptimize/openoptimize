import { describe, expect, it } from 'vitest'
import { stageOf } from '../src/lib/status'

const base = { status: 'ready', score: 50, target: 70, shared_with: null } as const
const done = { at: '2026-12-01T00:00:00Z', by: 'Sam', edited_since: false }

describe('a brief marked done', () => {
  it('reads Done in the list, whatever its score', () => {
    expect(stageOf({ ...base, done })).toBe('Done')
    expect(stageOf({ ...base, score: 95, done })).toBe('Done')
    expect(stageOf({ ...base, shared_with: 'Kim', done })).toBe('Done')
  })

  it('keeps reading Done once the draft was edited after', () => {
    expect(stageOf({ ...base, done: { ...done, edited_since: true } })).toBe('Done')
  })

  it('reads as before when it is not done', () => {
    expect(stageOf({ ...base, done: null })).toBe('Draft')
    expect(stageOf({ ...base, score: 80, done: null })).toBe('At target')
  })

  it('never hides a failed or building brief', () => {
    expect(stageOf({ ...base, status: 'failed', done })).toBe('Failed')
    expect(stageOf({ ...base, status: 'building', done })).toBe('Building')
  })
})
