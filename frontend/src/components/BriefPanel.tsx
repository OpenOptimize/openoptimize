import { useEffect, useMemo, useState, type ReactNode } from 'react'
import type { Brief, Result } from '@openoptimize/scorer'
import { ArrowLeft } from 'lucide-react'
import { pct, pts, termHint } from '@/lib/format'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { useTicker } from '@/score/useScore'
import { PagesPanel } from './Pages'
import { rangeText, ScoreEvidence, TermEvidence, tierLabel, tiers, type ScoredTerm } from './Evidence'

const covered = (list: ScoredTerm[]) => list.filter((t) => t.status === 'ok' || t.status === 'over').length

/** The score, what to do next and every term, each one click from its working. */
export type PagesControl = { error: string; rebuild: (urls: string[]) => Promise<void> }

export function BriefPanel({ brief, result, target, footer, pages }: { brief: Brief; result: Result | null; target: number; footer?: ReactNode; pages?: PagesControl }) {
  const [open, setOpen] = useState<string | null>(null)
  const [filter, setFilter] = useState<'all' | 'todo'>('all')
  const shown = useTicker(result?.score ?? 0)

  const terms = useMemo<ScoredTerm[]>(() => {
    if (!result) return []
    const byId = new Map(result.terms.map((t) => [t.id, t]))
    return brief.terms.flatMap((t) => {
      const r = byId.get(t.id)
      return r ? [{ ...t, ...r }] : []
    })
  }, [brief, result])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(null) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  if (!result) return <div className="card grid min-h-0 flex-1 place-items-center text-muted-foreground">Scoring…</div>

  const term = terms.find((t) => t.id === open)
  const met = result.score >= target

  return (
    <div className="card flex min-h-0 flex-1 flex-col overflow-hidden">
      {open ? (
        <>
          <div className="flex h-12 flex-none items-center gap-2 border-b px-3">
            <button onClick={() => setOpen(null)} aria-label="Back" className="grid size-8 place-items-center rounded-lg border hover:bg-accent"><ArrowLeft className="size-4" /></button>
            <span className="font-semibold">{term ? 'Why this term' : open === 'pages' ? 'Pages' : 'How the score adds up'}</span>
            <kbd className="ml-auto">Esc</kbd>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-5">
            {term ? <TermEvidence brief={brief} term={term} />
              : open === 'pages' && pages ? <PagesPanel brief={brief} error={pages.error} rebuild={pages.rebuild} />
                : <ScoreEvidence brief={brief} result={result} target={target} />}
          </div>
        </>
      ) : (
        <>
          <button onClick={() => setOpen('score')} className="m-2 flex-none rounded-[10px] bg-muted p-4 text-left hover:bg-accent">
            <div className="flex items-end gap-3">
              <span className="text-[44px] font-bold leading-[0.85] tracking-[-0.04em] tabular-nums" style={{ fontFamily: 'var(--num-font)' }} aria-label={`Score ${result.score} of 100`}>{shown}</span>
              <span className="pb-0.5 leading-tight text-muted-foreground">of 100<br />{met ? 'Target reached' : `${target - result.score} to reach ${target}`}</span>
              <span className="mb-0.5 ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Explain</span>
            </div>
            <div className="relative mt-4 h-2.5 rounded-full bg-track">
              <div className="h-full rounded-full transition-[width] duration-300" style={{ width: `${result.score}%`, background: met ? 'var(--good)' : 'var(--foreground)' }} />
              <div className="absolute -top-1 h-[18px] w-[3px] rounded-full bg-(--brand)" style={{ left: `calc(${target}% - 1.5px)` }} />
            </div>
            <div className="mt-3.5 grid grid-cols-3 gap-2 text-[12.5px]">
              {([['Coverage', result.coverage], ['Usage', result.usage], ['Structure', result.structure]] as const).map(([k, v]) => (
                <div key={k}><span className="text-muted-foreground">{k}</span> <span className="font-semibold tabular-nums">{pct(v)}</span></div>
              ))}
            </div>
          </button>

          {pages && (
            <button onClick={() => setOpen('pages')} className="mx-2 flex h-9 flex-none items-center gap-2 rounded-[10px] px-4 text-left hover:bg-muted">
              <span className="font-medium">Pages</span>
              <span className={pages.error ? 'text-over' : 'text-muted-foreground'}>{pages.error ? 'Last rebuild did not work' : `${brief.competitors.filter((c) => !c.excluded).length} of ${brief.competitors.length} read`}</span>
              <span className="ml-auto rounded-full border px-2.5 py-1 text-[12px] font-medium text-muted-foreground">Change</span>
            </button>
          )}

          {result.actions.length > 0 && (
            <div className="flex-none px-4 pb-3 pt-2">
              <h2 className="text-[12.5px] font-medium text-muted-foreground">Do next</h2>
              <ul className="mt-1.5">
                {result.actions.slice(0, 3).map((a) => (
                  <li key={a.id}>
                    <button onClick={() => setOpen(a.termId ?? 'score')} title={a.detail} className="-mx-2 flex h-8 w-[calc(100%+1rem)] items-center gap-2.5 rounded-lg px-2 text-left hover:bg-muted">
                      <span className="min-w-0 flex-1 truncate font-medium">{a.text}</span>
                      <span className="rounded-full bg-(--ok-bg) px-2 py-px text-[12px] font-semibold tabular-nums text-(--ok-fg)">{pts(a.gain)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex flex-none items-center border-t px-4 py-2.5">
            <div className="seg">
              <button aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>All terms</button>
              <button aria-pressed={filter === 'todo'} onClick={() => setFilter('todo')}>To do</button>
            </div>
            <span className="ml-auto text-[12.5px] tabular-nums text-muted-foreground">{covered(terms)} of {terms.length} covered</span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
            <TooltipProvider delay={300}>
            {tiers.map((tier) => {
              const all = terms.filter((t) => t.tier === tier)
              const list = filter === 'todo' ? all.filter((t) => t.status !== 'ok') : all
              if (all.length === 0) return null
              return (
                <section key={tier} className="mt-3">
                  <h3 className="flex items-baseline justify-between text-[12.5px] font-medium">{tierLabel[tier]}<span className="font-normal tabular-nums text-muted-foreground">{covered(all)} of {all.length}</span></h3>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {list.map((t) => (
                      <Tooltip key={t.id}>
                        <TooltipTrigger className="tag" data-status={t.status} aria-label={`${t.term}. ${termHint(t)}`} onClick={() => setOpen(t.id)}>{t.term}<b>{t.count}/{rangeText(t)}</b></TooltipTrigger>
                        <TooltipContent>{termHint(t)}</TooltipContent>
                      </Tooltip>
                    ))}
                    {list.length === 0 && <span className="text-[12.5px] text-muted-foreground">All in range.</span>}
                  </div>
                </section>
              )
            })}
            </TooltipProvider>
            {footer}
          </div>
        </>
      )}
    </div>
  )
}
