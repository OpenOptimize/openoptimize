import type { Ref } from 'react'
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
 */
export function ScoreChip({ score, target, open, onOpen, ref }: { score: number | null; target: number; open: boolean; onOpen: () => void; ref?: Ref<HTMLButtonElement> }) {
  return (
    <button ref={ref} type="button" aria-label={scoreChipLabel(score, open)} title={open ? 'Close the brief' : 'Open the brief'} aria-expanded={open} className="score-chip flex-none" onClick={onOpen}>
      <Ring value={score} target={target} />
      {score !== null && <span aria-hidden>{score}</span>}
    </button>
  )
}
