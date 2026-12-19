import type { BriefRow } from './types'

export type Stage = 'Done' | 'Building' | 'Choose pages' | 'Failed' | 'Draft' | 'With writer' | 'At target'

/** The one word a brief's row shows, worked out from what is true about it. */
export function stageOf(b: Pick<BriefRow, 'status' | 'score' | 'target' | 'shared_with' | 'done'>): Stage {
  if (b.status === 'queued' || b.status === 'building') return 'Building'
  if (b.status === 'choosing') return 'Choose pages'
  if (b.status === 'failed') return 'Failed'
  // A finished draft says so, whatever its score: the team decided.
  if (b.done) return 'Done'
  if (b.score !== null && b.score >= b.target) return 'At target'
  return b.shared_with ? 'With writer' : 'Draft'
}

export const stageTag: Record<Stage, string> = { Building: 'missing', 'Choose pages': 'low', Failed: 'over', Draft: 'missing', 'With writer': 'low', 'At target': 'ok', Done: 'ok' }
