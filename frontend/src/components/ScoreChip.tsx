import type { Ref } from 'react'
import { PanelRight } from 'lucide-react'
import { Ring } from './Ring'

/** What the chip says to a screen reader: the score in full, and what pressing it does. */
export function scoreChipLabel(score: number | null, open = false): string {
  const does = open ? 'Close the brief.' : 'Open the brief.'
  return score === null ? `Score not known yet. ${does}` : `Score ${score} of 100. ${does}`
}

/**
 * The score in the editor bar, wherever the brief is a drawer (under 1024 px), in the score ring's
 * style. It does the Show brief button's job: pressing it opens the brief. Until the draft has been
 * scored it shows the ring's empty, dashed state, never a zero.
 *
 * `plain` draws the Show brief button in its place, from 1024 px up. One button for both, so a
 * window zoomed across 1024 px keeps focus on it.
 */
export function ScoreChip({ score, target, open, onOpen, plain = false, ref }: { score: number | null; target: number; open: boolean; onOpen: () => void; plain?: boolean; ref?: Ref<HTMLButtonElement> }) {
  if (plain) return <button ref={ref} type="button" aria-label="Show brief" title="Show brief" aria-expanded={false} className="tool flex-none" onClick={onOpen}><PanelRight className="size-4" /></button>
  return (
    <button ref={ref} type="button" aria-label={scoreChipLabel(score, open)} title={open ? 'Close the brief' : 'Open the brief'} aria-expanded={open} className="score-chip flex-none" onClick={onOpen}>
      <Ring value={score} target={target} />
      {/* Its room is kept before the first score is in, so the buttons beside it never move under a press. */}
      <span aria-hidden className="min-w-[2ch] text-center">{score}</span>
    </button>
  )
}
