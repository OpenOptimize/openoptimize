// Clicks of a site that moved and of the one that took over, with their total (docs/decisions/0224).
import { useState } from 'react'
import { count, dayName } from '@/lib/sites'
import type { MovePoint } from '@/lib/types'
import { dateLabels, named, roundUp, stretches, Tip, useWidth } from './LineChart'

const LINES = [['total', 'Both', 'var(--foreground)', 1.5], ['old', '', 'var(--muted-foreground)', 1.5], ['new', '', 'var(--brand)', 2]] as const
const [HEAD, HEIGHT] = [18, 200]
const DAY = 86_400_000

export function MoveChart({ points, movedOn, names }: { points: MovePoint[]; movedOn: string; names: { old: string; new: string } }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  if (!points.length) return null
  const high = roundUp(Math.max(1, ...points.flatMap((p) => [p.total ?? 0, p.old ?? 0, p.new ?? 0])))
  const ticks = [0, high / 2, high]
  const left = 10 + Math.max(...ticks.map((t) => count(t).length)) * 6.8
  const end = points.length - 1
  const step = end > 0 ? (width - left - 8) / end : 0
  const x = (n: number) => left + step * n
  const y = (value: number) => HEAD + (HEIGHT - HEAD) * (1 - value / high)
  const { thin, labeled } = dateLabels(points.length, width - left - 8)
  // Drawn where the first point that ends after the move starts, as the days before it are the old site's.
  const time = (day: string) => Date.parse(`${day}T00:00:00Z`)
  const first = points.findIndex((p) => p.end >= movedOn)
  const into = first < 0 ? 0 : (time(movedOn) - time(points[first]!.end)) / Math.max(DAY, end > 0 ? time(points[end]!.end) - time(points[end - 1]!.end) : DAY)
  const moved = first < 0 || points[0]!.start > movedOn ? null : x(Math.max(0, first + into))
  const name = (key: (typeof LINES)[number][0]) => (key === 'total' ? 'Both' : names[key])
  const tip = at === null ? undefined : points[at]
  const said = (v: number | null) => (v === null ? 'Unknown' : count(v))
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  return (
    <div className="grid gap-3">
      <ul className="flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-muted-foreground">
        {LINES.map(([key, , color]) => <li key={key} className="flex items-center gap-2"><span aria-hidden className="h-0.5 w-3.5 flex-none rounded-full" style={{ background: color }} />{name(key)}</li>)}
      </ul>
      <div ref={box} className="relative" style={{ minHeight: HEIGHT + 20 }} onPointerLeave={() => setAt(null)}>
        {width > 0 && (
          <svg
            width={width} height={HEIGHT + 20} tabIndex={0} role="img" className="block rounded-md"
            aria-label={`Clicks of both sites, ${named({ start: points[0]!.start, end: points[end]!.end })}. Use the arrow keys to read each point.`}
            onBlur={() => setAt(null)}
            onKeyDown={(e) => {
              if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
              e.preventDefault()
              move(e.key === 'ArrowRight' ? 1 : -1)
            }}
            onPointerMove={(e) => setAt(Math.min(end, Math.max(0, Math.round((e.nativeEvent.offsetX - left) / (step || 1)))))}
          >
            {ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" />
                <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted-foreground)">{count(t)}</text>
              </g>
            ))}
            {moved !== null && (
              <g>
                <line x1={moved} x2={moved} y1={HEAD - 4} y2={HEIGHT} stroke="var(--muted-foreground)" strokeDasharray="3 3" />
                <text x={moved} y={10} textAnchor={moved < left + 30 ? 'start' : moved > width - 40 ? 'end' : 'middle'} fontSize="11" fill="var(--muted-foreground)">Moved</text>
              </g>
            )}
            {at !== null && <line x1={x(at)} x2={x(at)} y1={HEAD} y2={HEIGHT} stroke="var(--muted-foreground)" />}
            {LINES.map(([key, , color, stroke]) => stretches(points.map((p) => p[key])).map((run) => (
              run.length > 1
                ? <polyline key={`${key}${run[0]![0]}`} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke={color} strokeWidth={stroke} strokeLinejoin="round" strokeLinecap="round" />
                : <circle key={`${key}${run[0]![0]}`} cx={x(run[0]![0])} cy={y(run[0]![1])} r="2.5" fill={color} />
            )))}
            {points.map((p, n) => labeled(n) && <text key={p.start} x={x(n)} y={HEIGHT + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'} fontSize="11" fill="var(--muted-foreground)">{dayName(p.start)}</text>)}
          </svg>
        )}
        {tip && at !== null && (
          <Tip x={x(at)} width={width}>
            <b className="block font-semibold">{named(tip)}</b>
            {LINES.map(([key, , color]) => <span key={key} className="flex items-center gap-2 text-muted-foreground"><span aria-hidden className="h-0.5 w-3.5 flex-none rounded-full" style={{ background: color }} />{name(key)}<b className="ml-auto pl-3 font-semibold tabular-nums text-foreground">{said(tip[key])}</b></span>)}
            {tip.part && <span className="block text-muted-foreground">Some of it is missing</span>}
          </Tip>
        )}
        <span className="sr-only" aria-live="polite">{tip ? `${named(tip)}: ${LINES.map(([key]) => `${name(key)} ${said(tip[key])}`).join(', ')}` : ''}</span>
      </div>
    </div>
  )
}
