// The parts of an alert that its row and its panel share.
import type { ReactNode } from 'react'
import { ChevronDown } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { ago } from '@/lib/format'
import { better, figure, LEVELS } from '@/lib/alerts'
import { dayName } from '@/lib/sites'
import type { AlertFigure, AlertRow, AlertSeverity, AlertStatus } from '@/lib/types'

const LOOKS: Record<AlertSeverity, string> = { look: 'bg-over', watch: 'bg-warn', good: 'bg-good' }
/** The words say it too, so it never rests on the color alone. */
export const Level = ({ of }: { of: AlertSeverity }) => <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-foreground"><span aria-hidden className={`size-2 flex-none rounded-full ${LOOKS[of]}`} />{LEVELS[of]}</span>

/** What it is now, and what it was. */
export function Moved({ of, named = false }: { of: AlertFigure; named?: boolean }) {
  const up = better(of)
  return (
    <span className="whitespace-nowrap tabular-nums">
      {named && `${of.name} `}
      <span className={up === null ? 'text-foreground' : up ? 'text-good' : 'text-over'}>{figure(of.now, of.unit)}</span>
      {of.before !== null && <>, was {figure(of.before, of.unit)}</>}
    </span>
  )
}

/** Most checks compare weeks, so they can say when they found it and not when it began. */
export const beganOn = (row: AlertRow) => (row.began !== null && row.since !== null && row.began < row.since ? row.began : null)

/** The reader's own day of a moment, as a day of figures is written. */
function here(iso: string): string {
  const at = new Date(iso)
  return [at.getFullYear(), at.getMonth() + 1, at.getDate()].map((n) => String(n).padStart(2, '0')).join('-')
}

export function when(row: AlertRow): string {
  if (row.status === 'open') return beganOn(row) ? `Since ${dayName(row.began!, true)}` : row.since ? `Found ${dayName(row.since, true)}` : `Found ${ago(row.created).toLowerCase()}`
  if (row.status === 'snoozed' && row.snoozed_until) return `Until ${dayName(here(row.snoozed_until), true)}`
  const by = row.changed_by ? ` by ${row.changed_by}` : ''
  const at = dayName(here(row.changed), true)
  return row.status === 'dismissed' ? `Dismissed${by}, ${at}` : by || !row.over ? `Resolved${by}, ${at}` : `Over since ${at}`
}

const DAY = 86_400_000
const SNOOZES: [string, number][] = [['1 week', 7], ['2 weeks', 14], ['4 weeks', 28]]
export type Mark = (status: AlertStatus, until?: string) => void

/** What can be done with one alert, or with several of one status. */
export function Actions({ status, over = false, busy, mark, children }: { status: AlertStatus; over?: boolean; busy: boolean; mark: Mark; children?: ReactNode }) {
  const look = 'btn max-sm:h-10'
  if (status !== 'open') return over ? <>{children}</> : <><button className={look} disabled={busy} onClick={() => mark('open')}>Open again</button>{children}</>
  return (
    <>
      <button className={look} disabled={busy} title="You dealt with it. It opens again if it’s still there in 4 weeks." onClick={() => mark('resolved')}>Resolve</button>
      <Popover>
        <PopoverTrigger render={<button className={look} disabled={busy} title="Hide it for a while" />}>Snooze<ChevronDown aria-hidden className="size-3.5" /></PopoverTrigger>
        <PopoverContent align="start" className="w-36 gap-0 p-1 text-[13.5px]">
          {SNOOZES.map(([name, days]) => <button key={days} className="nav-item flex-none max-sm:h-10" onClick={() => mark('snoozed', new Date(Date.now() + days * DAY).toISOString())}>{name}</button>)}
        </PopoverContent>
      </Popover>
      <button className={look} disabled={busy} title="It isn’t a problem. You won’t hear of it again unless it has been over for a week and comes back." onClick={() => mark('dismissed')}>Dismiss</button>
      {children}
    </>
  )
}
