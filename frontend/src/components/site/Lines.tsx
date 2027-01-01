// A few lines on one scale: parts of the same whole, over the same dates.
import { useState } from 'react'
import { MEASURES, shown, type Measure } from '@/lib/sites'
import type { DayRange } from '@/lib/types'
import { dateLabels, named, scaleOf, stretches, Tip, useWidth } from './LineChart'

/** No value where nothing is known of it, which breaks the line. */
export type Line = { name: string; color: string; values: (number | null)[] }
const HEAD = 8

export function Key({ color, children }: { color: string; children: string }) {
  return <span className="flex items-center gap-2"><span aria-hidden className="h-0.5 w-3.5 flex-none rounded-full" style={{ background: color }} />{children}</span>
}

export function Lines({ lines, days, of, gap, height = 150, label = MEASURES[of], format = (v) => shown(v, of) }: { lines: Line[]; days: (DayRange & { part?: boolean })[]; of: Measure; /** What to say of a point without a value, when it isn't missing. */ gap?: (n: number) => string; height?: number; label?: string; format?: (value: number | null) => string }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const { low, high } = scaleOf(lines.flatMap((l) => l.values).filter((v): v is number => v !== null), of)
  const ticks = [low, (low + high) / 2, high]
  const tick = (n: number) => (of === 'ctr' ? `${n}%` : n.toLocaleString('en-AU'))
  const left = 12 + Math.max(...ticks.map((t) => tick(t).length)) * 6.8
  const end = days.length - 1
  const step = end > 0 ? (width - left - 8) / end : 0
  const x = (n: number) => left + step * n
  const y = (value: number) => HEAD + (height - HEAD) * (1 - (value - low) / (high - low))
  const { thin, labeled } = dateLabels(days.length, width - left - 8)
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : days.length)) + by)))
  const said = (value: number | null | undefined) => (value == null ? (at !== null && gap?.(at)) || 'Missing' : format(value))
  if (!days.length) return null
  const tip = at === null ? undefined : days[at]
  const partly = !!tip?.part && tip.start !== tip.end
  return (
    <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
      {width > 0 && (
        <svg
          width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
          aria-label={`${label}: ${lines.map((l) => l.name).join(', ')}. ${named({ start: days[0]!.start, end: days[end]!.end })}. Use the arrow keys to read each point.`}
          onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
            e.preventDefault()
            move(e.key === 'ArrowRight' ? 1 : -1)
          }}
          onPointerMove={(e) => setAt(Math.min(end, Math.max(0, Math.round((e.nativeEvent.offsetX - left) / (step || 1)))))}
        >
          <g fontSize="11" fill="var(--muted-foreground)">
            {ticks.map((t) => <g key={t}><line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" /><text x={left - 8} y={y(t) + 4} textAnchor="end">{tick(t)}</text></g>)}
            {days.map((d, n) => labeled(n) && <text key={d.start} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'}>{named({ start: d.start, end: d.start }).replace(/ \d{4}$/, '')}</text>)}
          </g>
          {at !== null && <line x1={x(at)} x2={x(at)} y1={HEAD} y2={height} stroke="var(--muted-foreground)" />}
          {[...lines].reverse().map((l) => (
            <g key={l.name}>
              {stretches(l.values).map((run) => (run.length > 1
                ? <polyline key={run[0]![0]} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke={l.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
                : <circle key={run[0]![0]} cx={x(run[0]![0])} cy={y(run[0]![1])} r="2.5" fill={l.color} />))}
              {at !== null && l.values[at] != null && <circle cx={x(at)} cy={y(l.values[at])} r="4" fill={l.color} stroke="var(--panel)" strokeWidth="2" />}
            </g>
          ))}
        </svg>
      )}
      {tip && at !== null && (
        <Tip x={x(at)} width={width}>
          <span className="block text-muted-foreground">{named(tip)}</span>
          {partly && <span className="block text-muted-foreground">Some days are missing</span>}
          {lines.map((l) => <span key={l.name} className="flex items-center gap-4"><Key color={l.color}>{l.name}</Key><b className="ml-auto font-semibold tabular-nums">{said(l.values[at])}</b></span>)}
        </Tip>
      )}
      <span className="sr-only" aria-live="polite">{tip && at !== null ? `${named(tip)}: ${partly ? 'Some days are missing. ' : ''}${lines.map((l) => `${l.name} ${said(l.values[at])}`).join('. ')}` : ''}</span>
    </div>
  )
}
