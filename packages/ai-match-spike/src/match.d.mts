// Types for the one spike 1 rule that spike 2 reuses.
export function decideWithFloor(
  pairs: { entailment: number; contradiction: number; sim: number }[],
  floor?: number,
  entailThreshold?: number,
): 'covered' | 'contradicted' | 'missing'
