import type { BriefRow } from './types'

export type Stage = 'Building' | 'Failed' | 'Draft' | 'With writer' | 'At target'

/** The one word a brief's row shows, worked out from what is true about it. */
export function stageOf(b: Pick<BriefRow, 'status' | 'score' | 'target' | 'shared_with'>): Stage {
  if (b.status === 'queued' || b.status === 'building') return 'Building'
  if (b.status === 'failed') return 'Failed'
  if (b.score !== null && b.score >= b.target) return 'At target'
  return b.shared_with ? 'With writer' : 'Draft'
}

export const stageTag: Record<Stage, string> = { Building: 'missing', Failed: 'over', Draft: 'missing', 'With writer': 'low', 'At target': 'ok' }
