// How many of a site's pages were indexed on each day any were checked, under how many were checked.
import { useState } from 'react'
import { count, dayName } from '@/lib/sites'
import { plusDays } from '@/lib/days'
import type { IndexList } from '@/lib/types'
import { dateLabels, roundUp, stretches, Tip, useWidth } from './LineChart'
import { MarkLayer, MarkLines, MarksBar, useMarks } from './Marks'

const HEAD = 6
type Day = IndexList['days'][number]
const LINES = [['indexed', 'Indexed', 'var(--brand)', 2], ['checked', 'Checked', 'var(--muted-foreground)', 1.5]] as const

/** Every day from the first to the last, so a day with no checks is a gap and not a straight line. */
export function everyDay(days: Day[]): { day: string; found: Day | null }[] {
  if (!days.length) return []
  const by = new Map(days.map((d) => [d.day, d]))
  const all: { day: string; found: Day | null }[] = []
  for (let day = days[0]!.day; day <= days.at(-1)!.day; day = plusDays(day, 1)) all.push({ day, found: by.get(day) ?? null })
  return all
}

export function IndexChart({ days, height }: { days: Day[]; height: number }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const points = everyDay(days)
  const high = roundUp(Math.max(1, ...days.map((d) => d.checked)))
  const ticks = [0, high / 2, high]
  const left = 10 + Math.max(...ticks.map((t) => count(t).length)) * 6.8
  const end = points.length - 1
  const step = end > 0 ? (width - left - 8) / end : 0
  const x = (n: number) => left + step * n
  const under = (across: number) => Math.min(end, Math.max(0, Math.round((across - left) / (step || 1))))
  const spans = points.map((p) => ({ start: p.day, end: p.day }))
  const marks = useMarks(spans, step)
  const y = (value: number) => HEAD + (height - HEAD) * (1 - value / high)
  const { thin, labeled } = dateLabels(points.length, width - left - 8)
  const tip = at === null ? undefined : points[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  if (!points.length) return null
  const say = (p: (typeof points)[number]) => `${dayName(p.day, true)}: ${p.found ? LINES.map(([key, label]) => `${label} ${count(p.found![key])}`).join(', ') : 'nothing checked'}`
  return (
    <div>
      <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
        {width > 0 && (
          <svg
            width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
            aria-label={`Pages indexed and checked, ${dayName(points[0]!.day, true)} to ${dayName(points[end]!.day, true)}. Use the arrow keys to read each day.${marks.hint}`}
            onBlur={() => setAt(null)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && marks.press) {
                // Or the same press puts a new line in the note that opens.
                e.preventDefault()
                marks.press(at)
              }
              if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
              e.preventDefault()
              move(e.key === 'ArrowRight' ? 1 : -1)
            }}
            onClick={(e) => { if ((e.nativeEvent as PointerEvent).pointerType === 'mouse') marks.press?.(under(e.nativeEvent.offsetX)) }}
            onPointerMove={(e) => setAt(under(e.nativeEvent.offsetX))}
          >
            {ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" />
                <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted-foreground)">{count(t)}</text>
              </g>
            ))}
            {at !== null && <line x1={x(at)} x2={x(at)} y1={HEAD} y2={height} stroke="var(--muted-foreground)" />}
            {[...LINES].reverse().map(([key, , color, stroke]) => (
              <g key={key} data-line={key}>
                {stretches(points.map((p) => p.found && p.found[key])).map((run) => (run.length > 1
                  ? <polyline key={run[0]![0]} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke={color} strokeWidth={stroke} strokeLinejoin="round" strokeLinecap="round" />
                  : <circle key={run[0]![0]} cx={x(run[0]![0])} cy={y(run[0]![1])} r="3" fill={color} />))}
                {tip?.found && at !== null && <circle cx={x(at)} cy={y(tip.found[key])} r="4" fill={color} stroke="var(--panel)" strokeWidth="2" />}
              </g>
            ))}
            {points.map((p, n) => labeled(n) && <text key={p.day} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'} fontSize="11" fill="var(--muted-foreground)">{dayName(p.day)}</text>)}
            <MarkLayer placed={marks.placed} x={x} step={step} foot={height} />
          </svg>
        )}
        {tip && at !== null && (
          <Tip x={x(at)} width={width}>
            <span className="block text-muted-foreground">{dayName(tip.day, true)}</span>
            {tip.found ? LINES.map(([key, label, color]) => <Key key={key} color={color} label={label} value={count(tip.found![key])} />) : <span className="block">Nothing checked</span>}
            <MarkLines marks={marks.at(at)} point={spans[at]!} />
          </Tip>
        )}
        <span className="sr-only" aria-live="polite">{tip && at !== null ? say(tip) + marks.say(at) : ''}</span>
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-5 text-[12.5px] text-muted-foreground">{LINES.map(([key, label, color]) => <Key key={key} color={color} label={label} />)}<MarksBar className="ml-auto max-sm:-ml-2" /></div>
    </div>
  )
}

function Key({ color, label, value }: { color: string; label: string; value?: string }) {
  return (
    <span className="flex items-center gap-2 text-muted-foreground">
      <span aria-hidden className="h-0.5 w-3.5 flex-none rounded-full" style={{ background: color }} />
      {label}
      {value !== undefined && <b className="ml-auto pl-3 font-semibold tabular-nums text-foreground">{value}</b>}
    </span>
  )
}
