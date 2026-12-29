// Every term in one table, to check a brief rather than write from it.
import { useRef, useState } from 'react'
import type { Brief } from '@openoptimize/scorer'
import { ArrowDown, ArrowUp, Check, Copy } from 'lucide-react'
import { copyText } from '@/lib/clipboard'
import { uncover } from '@/lib/uncover'
import { cell, columns, finds, firstDirection, foundAs, sorted, termsTsv, type Column, type Order } from '@/lib/terms-table'
import type { ScoredTerm } from './Evidence'
import { LeftOut, leftOutOf, type LeftOutControl } from './LeftOut'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from './ui/dialog'
import { Input } from './ui/input'

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  brief: Brief
  terms: ScoredTerm[]
  openTerm: (id: string) => void
  /** Where focus goes once the table closes: into the term it opened, or back to its button. */
  focusAfter: (openedTerm: boolean) => HTMLElement | null
  leftOut?: LeftOutControl
}

/** The search and order are kept while the brief is open, so coming back from a term finds the table as it was. */
export function TermsDialog({ open, onOpenChange, brief, terms, openTerm, focusAfter, leftOut }: Props) {
  const [view, setView] = useState<'terms' | 'left'>('terms')
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set())
  const [search, setSearch] = useState('')
  const [order, setOrder] = useState<Order>({ by: 'weight', direction: 'descending' })
  const [copied, setCopied] = useState('')
  const box = useRef<HTMLInputElement>(null)
  const body = useRef<HTMLTableSectionElement>(null)
  // The term last opened from the table, to put focus back on its row.
  const last = useRef<string | null>(null)
  const read = brief.competitors.filter((c) => !c.excluded).length
  const rows = sorted(terms.filter((t) => finds(t, search)), order)

  const sortBy = (by: Column) => {
    setCopied('')
    setOrder(order.by === by ? { by, direction: order.direction === 'ascending' ? 'descending' : 'ascending' } : { by, direction: firstDirection(by) })
  }
  const copy = async () => {
    const done = await copyText(termsTsv(rows))
    setCopied(done ? `Copied ${rows.length} ${rows.length === 1 ? 'term' : 'terms'}` : 'Could not copy. Try again.')
  }
  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) return; last.current = null; setCopied(''); onOpenChange(false) }}>
      <DialogContent
        className="terms-dialog flex flex-col gap-3 overflow-hidden p-5 text-[13.5px] max-sm:p-3.5 sm:max-w-[min(960px,calc(100%-2rem))]"
        initialFocus={() => (last.current && body.current?.querySelector<HTMLElement>(`[data-term="${CSS.escape(last.current)}"]`)) || box.current}
        finalFocus={() => focusAfter(last.current !== null)}
      >
        <DialogHeader className="flex-none pr-8">
          <DialogTitle className="text-[16px] font-semibold">All terms</DialogTitle>
          <DialogDescription className="text-[12.5px]">{view === 'left' ? `Words on 3 or more of the ${read} pages read that are not in your terms, most useful first.` : <>Pages and In headings are out of the {read} pages read. Usual uses is the lower quartile to the second highest of the pages that use a term, or to the highest when only one or two do. Target is that range adjusted for page length, and starts at 1 for the main keyword.</>}</DialogDescription>
        </DialogHeader>
        <div className="seg flex-none self-start" role="group" aria-label="Which words">
          <button type="button" aria-pressed={view === 'terms'} onClick={() => setView('terms')}>In the brief</button>
          <button type="button" aria-pressed={view === 'left'} onClick={() => setView('left')}>Left out{brief.dropped || brief.off?.length ? ` ${leftOutOf(brief).length}` : ''}</button>
        </div>
        {view === 'left' ? <LeftOut brief={brief} search={search} onSearch={setSearch} ticked={ticked} onTick={setTicked} control={leftOut} /> : <>
        <div className="flex flex-none flex-wrap items-center gap-2">
          <Input ref={box} type="search" aria-label="Search terms" placeholder="Search terms" value={search} onChange={(e) => { setSearch(e.target.value); setCopied('') }} className="h-8 min-w-0 flex-1 sm:max-w-72" />
          <span className="text-[12.5px] tabular-nums text-muted-foreground" role="status">{copied || (search.trim() ? `${rows.length} of ${terms.length} terms` : `${terms.length} ${terms.length === 1 ? 'term' : 'terms'}`)}</span>
          <button type="button" className="btn ml-auto" disabled={rows.length === 0} title="Copies the rows shown, to paste into a spreadsheet" onClick={() => void copy()}>
            {copied.startsWith('Copied') ? <Check className="size-4 text-good" /> : <Copy className="size-4" />}Copy
          </button>
        </div>
        {/* The scroller takes focus, so it can be scrolled sideways from the keyboard. `relative` keeps text for screen readers inside it. */}
        <div className="relative min-h-0 flex-auto overflow-auto overscroll-contain" tabIndex={0} role="region" aria-label="Terms table"
          onFocus={({ currentTarget, target }) => { if (target !== currentTarget) requestAnimationFrame(() => uncover(currentTarget, target)) }}>
          <table className="ev-table wide-table mt-0!">
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.key} scope="col" className={c.numeric ? 'n' : undefined} aria-sort={order.by === c.key ? order.direction : undefined}>
                    <button type="button" aria-pressed={order.by === c.key} onClick={() => sortBy(c.key)}>
                      {c.label}{order.by === c.key && (order.direction === 'ascending' ? <ArrowUp className="ml-0.5 inline size-3 align-[-1px]" aria-hidden /> : <ArrowDown className="ml-0.5 inline size-3 align-[-1px]" aria-hidden />)}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody ref={body}>
              {rows.map((t) => {
                const as = foundAs(t, search)
                return (
                  <tr key={t.id}>
                    {columns.map((c) => c.key === 'term' ? (
                      <th key={c.key} scope="row">
                        <button type="button" data-term={t.id} className="text-left [overflow-wrap:anywhere]" onClick={() => { last.current = t.id; openTerm(t.id) }}>{t.term}</button>
                        {as && <span className="block text-[12px] text-muted-foreground">also counts "{as}"</span>}
                      </th>
                    ) : (
                      <td key={c.key} className={c.numeric ? 'n' : 'whitespace-nowrap'} data-status={c.key === 'status' ? t.status : undefined}>{cell(t, c.key)}</td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
          {rows.length === 0 && <p className="py-4 text-muted-foreground">{terms.length ? `No term matches "${search.trim()}".` : 'No terms here.'}</p>}
        </div>
        </>}
      </DialogContent>
    </Dialog>
  )
}
