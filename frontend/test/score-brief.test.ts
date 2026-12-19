import { describe, expect, it } from 'vitest'
import type { Brief } from '@openoptimize/scorer'
import { forScoring } from '../src/score/useScore'

describe('forScoring', () => {
  it('leaves the AI answers out of what the scorer is sent', () => {
    const brief = { keyword: 'x', terms: [], ai: { samples: [{ text: 'long' }] } } as unknown as Brief
    const sent = forScoring(brief) as Brief & { ai?: unknown }
    expect(sent.ai).toBeUndefined()
    expect(sent.keyword).toBe('x')
    expect((brief as Brief & { ai?: unknown }).ai).toBeDefined()
  })
})
