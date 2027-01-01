// What an alert is about, day by day, with the days it held on.
import { useState } from 'react'
import { MarkLayer, MarkLines, useMarks } from '@/components/site/Marks'
import { dateLabels, roundUp, stretches, Tip, useWidth } from '@/components/site/LineChart'
import { figure } from '@/lib/alerts'
import { dayName } from '@/lib/sites'
import type { AlertSeries } from '@/lib/types'

const HEAD = 6
type Span = { first: string; last: string }
export function AlertChart({ series, began = null, spans = [], line = null, said: heading, height = 130 }: {
  series: AlertSeries
  /** The day it began, which it has held since. */
  began?: string | null
  /** Or the days it held on. */
  spans?: Span[]
  /** A limit, drawn across. */
  line?: number | null
  /** What the chart is, for someone who can't see it. Left out, the figure each day. */
  said?: string
  height?: number
}) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const { points, unit } = series
  const values = points.map((p) => p.value)
  const known = values.filter((v): v is number => v !== null)
  // Position 1 is best, so that scale runs upside down.
  const down = unit === 'position'
  const low = down ? 1 : 0
  const high = down ? Math.max(5, Math.ceil(Math.max(1, line ?? 1, ...known))) : roundUp(Math.max(1, line ?? 1, ...known))
  const ticks = down ? [low, high] : [low, high / 2, high]
  const left = 10 + Math.max(...ticks.map((t) => figure(t, unit).length)) * 6.8
  const end = points.length - 1
  const step = end > 0 ? (width - left - 8) / end : 0
  const x = (n: number) => left + step * n
  const under = (across: number) => Math.min(end, Math.max(0, Math.round((across - left) / (step || 1))))
  const days = points.map((p) => ({ start: p.day, end: p.day }))
  const marks = useMarks(days, step)
  const y = (value: number) => HEAD + (height - HEAD) * (down ? (value - low) / (high - low) : 1 - (value - low) / (high - low))
  const { thin, labeled } = dateLabels(points.length, width - left - 8)
  const start = began ? points.findIndex((p) => p.day === began) : -1
  const held = began && start >= 0 ? [[start, end] as const] : spans.map((s) => [points.findIndex((p) => p.day === s.first), points.findIndex((p) => p.day === s.last)] as const).filter(([a, b]) => a >= 0 && b >= 0)
  const said = (n: number) => `${dayName(points[n]!.day, true)}: ${points[n]!.value === null ? 'no figures' : figure(points[n]!.value, unit)}`
  if (!points.length) return null
  return (
    <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
      {width > 0 && (
        <svg
          width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
          aria-label={`${heading ?? `${series.name} each day`}, ${dayName(points[0]!.day, true)} to ${dayName(points[end]!.day, true)}${start >= 0 ? `. It began on ${dayName(began!, true)}` : ''}. Use the arrow keys to read each day.${marks.hint}`}
          onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && marks.press) {
              // Or the same press puts a new line in the note that opens.
              e.preventDefault()
              marks.press(at)
            }
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
            e.preventDefault()
            const by = e.key === 'ArrowRight' ? 1 : -1
            setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
          }}
          onClick={(e) => { if ((e.nativeEvent as PointerEvent).pointerType === 'mouse') marks.press?.(under(e.nativeEvent.offsetX)) }}
          onPointerMove={(e) => setAt(under(e.nativeEvent.offsetX))}
        >
          {/* A single day is a sliver, but still one to be seen. */}
          {held.map(([a, b]) => <rect key={a} x={x(a) - (a === b ? 2 : 0)} y={HEAD} width={Math.max(4, x(b) - x(a))} height={height - HEAD} fill="var(--accent)" />)}
          {ticks.map((t) => (
            <g key={t}>
              <line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" />
              <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted-foreground)">{figure(t, unit)}</text>
            </g>
          ))}
          {line !== null && <line x1={left} x2={width} y1={y(line)} y2={y(line)} stroke="var(--muted-foreground)" strokeDasharray="4 4" />}
          {at !== null && <line x1={x(at)} x2={x(at)} y1={HEAD} y2={height} stroke="var(--muted-foreground)" />}
          {stretches(values).map((run) => (run.length > 1
            ? <polyline key={run[0]![0]} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke="var(--brand)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
            : <circle key={run[0]![0]} cx={x(run[0]![0])} cy={y(run[0]![1])} r="2.5" fill="var(--brand)" />
          ))}
          {at !== null && values[at] !== null && <circle cx={x(at)} cy={y(values[at]!)} r="4.5" fill="var(--brand)" stroke="var(--panel)" strokeWidth="2" />}
          {points.map((p, n) => labeled(n) && <text key={p.day} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'} fontSize="11" fill="var(--muted-foreground)">{dayName(p.day)}</text>)}
          <MarkLayer placed={marks.placed} x={x} step={step} foot={height} />
        </svg>
      )}
      {at !== null && <Tip x={x(at)} width={width}>{said(at)}<MarkLines marks={marks.at(at)} point={days[at]!} /></Tip>}
      <span className="sr-only" aria-live="polite">{at !== null && `${said(at)}${marks.say(at)}`}</span>
    </div>
  )
}
