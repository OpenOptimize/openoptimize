import { useEffect, useRef, useState } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { onOverBudget, type BudgetStanding } from '@/lib/api'
import { monthName, usd } from '@/lib/format'

const primary = 'flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90'

/** Asks before paid work that could take the month over its budget (decision 0050). Mounted once, signed in. */
export function BudgetAsk() {
  const [standing, setStanding] = useState<BudgetStanding | null>(null)
  const answer = useRef<((go: boolean) => void) | null>(null)

  useEffect(() => {
    onOverBudget((s) => new Promise<boolean>((resolve) => {
      // A second question while one is open is answered no: one decision at a time.
      if (answer.current) { resolve(false); return }
      answer.current = resolve
      setStanding(s)
    }))
    return () => onOverBudget(null)
  }, [])

  const close = (go: boolean) => {
    answer.current?.(go)
    answer.current = null
    setStanding(null)
  }

  const s = standing
  return (
    <Dialog open={s !== null} onOpenChange={(open) => { if (!open) close(false) }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[440px]">
        {s && <>
          <DialogHeader>
            <DialogTitle className="text-[16px] font-semibold">This could go over the monthly budget</DialogTitle>
            <DialogDescription className="text-[13.5px]">
              {s.can_go_ahead
                ? 'Nothing has started. Go ahead if the work is worth it.'
                : 'Nothing has started. Only an owner or admin can go over the budget, so ask one of them to go ahead or raise it.'}
            </DialogDescription>
          </DialogHeader>
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5">
            <dt className="text-muted-foreground">Budget for {monthName(s.month)}</dt><dd className="text-right tabular-nums">{s.budget === null ? 'None' : usd(s.budget)}</dd>
            <dt className="text-muted-foreground">Spent so far</dt><dd className="text-right tabular-nums">{usd(s.spent)}</dd>
            <dt className="text-muted-foreground">Left</dt><dd className="text-right tabular-nums">{s.left === null ? '—' : usd(s.left)}</dd>
            <dt className="text-muted-foreground">This could cost up to</dt><dd className="text-right font-semibold tabular-nums">{usd(s.estimate)}</dd>
          </dl>
          <p className="text-[12.5px] text-muted-foreground">The estimate is the most it can cost. Saved results cost nothing, so it is often less.</p>
          <div className="flex justify-end gap-2">
            {s.can_go_ahead
              ? <><button className="btn" onClick={() => close(false)}>Cancel</button><button className={primary} onClick={() => close(true)}>Go ahead</button></>
              : <button className="btn" onClick={() => close(false)}>OK</button>}
          </div>
        </>}
      </DialogContent>
    </Dialog>
  )
}
