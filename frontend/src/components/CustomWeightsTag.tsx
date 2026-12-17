import type { Weights } from '@openoptimize/scorer'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { formatSplit, isCustomWeights } from '@/lib/weights'

/**
 * Shown beside a score whenever its brief uses a split other than the 65/10/25 default.
 * Hovering or focusing reveals the exact split used.
 */
export function CustomWeightsTag({ weights, compact = false }: { weights: Weights | null | undefined; compact?: boolean }) {
  if (!isCustomWeights(weights)) return null
  const detail = formatSplit(weights!)
  return (
    <TooltipProvider delay={150}>
      <Tooltip>
        <TooltipTrigger
          type="button"
          className={compact ? 'tag h-[20px]! px-2! text-[11px]!' : 'tag h-[22px]! px-2! text-[11.5px]!'}
          data-status="low"
          title={detail}
          aria-label={`Custom weights: ${detail}`}
        >
          Custom weights
        </TooltipTrigger>
        <TooltipContent>{detail}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}
