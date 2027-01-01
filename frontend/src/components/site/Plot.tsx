// A line for each of some figures over time, beside the period they are compared with. It knows nothing
// of what they are, so any kind of figure can be drawn with it.
import { useState } from 'react'
import type { DayRange } from '@/lib/types'
import { dateLabels, named, roundUp, stretches, Tip, useWidth } from './LineChart'

const DASH = '5 4'
export type Moment = DayRange & {
  before_start: string | null
  before_end: string | null
  part: boolean
  /** Google may still change it. Drawn dotted. */
  changing?: boolean
  /** Nothing came in for it. */
  missing: boolean
}
export type Line = {
  id: string
  label: string
  color: string
  now: (number | null)[]
  before: (number | null)[]
  shown: (value: number | null) => string
  /** At the side of the chart. */
  tick: (value: number) => string
  most?: number
}

export function Mark({ color, look = 'line' }: { color: string; look?: 'line' | 'dashed' | 'dotted' }) {
  return (
    <svg aria-hidden width="16" height="4" className="flex-none">
      <line x1={look === 'dotted' ? 1 : 0} x2="16" y1="2" y2="2" stroke={color} strokeWidth={look === 'dashed' ? 1.5 : look === 'dotted' ? 2 : 2.5} strokeDasharray={look === 'dashed' ? DASH : look === 'dotted' ? '1 5' : undefined} strokeLinecap={look === 'dotted' ? 'round' : undefined} />
    </svg>
  )
}

/** Each line keeps to its own scale. One or two are labeled at the sides, and with more the pointer reads them. */
export function Plot({ lines: given, points, height }: { lines: Line[]; points: Moment[]; height: number }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const lines = given.map((l) => {
    const values = [...l.now, ...l.before].filter((v): v is number => v !== null)
    const high = Math.min(roundUp(Math.max(1, ...values)), l.most ?? Infinity)
    // More refunds than sales come to less than nothing.
    const least = Math.min(0, ...values)
    const low = least < 0 ? -roundUp(-least) : 0
    return { ...l, ticks: [high, (high + low) / 2, low], part: (v: number) => (high - v) / (high - low) }
  })
  const sides = lines.length < 3 ? lines : []
  const room = (side: (typeof lines)[number] | undefined) => (side ? Math.max(...side.ticks.map((t) => side.tick(t).length)) * 6.8 + 12 : 4)
  const [left, right] = [room(sides[0]), room(sides[1])]
  const head = sides.length ? 24 : 8
  const end = points.length - 1
  const step = end > 0 ? (width - left - right) / end : 0
  const x = (n: number) => left + step * n
  const y = (part: number) => head + (height - head) * part
  const { thin, labeled } = dateLabels(points.length, width - left - right)
  const tip = at === null ? undefined : points[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  const was = (p: Moment) => (p.before_start && p.before_end ? named({ start: p.before_start, end: p.before_end }) : '')
  if (!points.length) return null
  const say = (p: Moment, n: number) => `${named(p)}: ${p.missing ? 'missing' : lines.map((l) => `${l.label} ${l.shown(l.now[n]!)}${was(p) ? `, was ${l.shown(l.before[n] ?? null)}` : ''}`).join('. ')}${p.changing ? '. May still change' : ''}`
  return (
    <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
      {width > 0 && (
        <svg
          width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
          aria-label={`${lines.map((l) => l.label).join(', ')}, ${named({ start: points[0]!.start, end: points[end]!.end })}. Use the arrow keys to read each point.`}
          onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
            e.preventDefault()
            move(e.key === 'ArrowRight' ? 1 : -1)
          }}
          onPointerMove={(e) => setAt(Math.min(end, Math.max(0, Math.round((e.nativeEvent.offsetX - left) / (step || 1)))))}
        >
          {[0, 0.5, 1].map((part) => <line key={part} x1={left} x2={width - right} y1={y(part)} y2={y(part)} stroke="var(--border)" />)}
          <g fontSize="11" fill="var(--muted-foreground)">
            {sides.map(({ id, label, ticks, tick }, side) => (
              <g key={id}>
                <text x={side ? width : 0} y={11} textAnchor={side ? 'end' : 'start'}>{label}</text>
                {ticks.map((t, n) => <text key={n} x={side ? width : left - 8} y={y(n / 2) + 4} textAnchor="end">{tick(t)}</text>)}
              </g>
            ))}
            {points.map((p, n) => labeled(n) && <text key={p.start} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'}>{named({ start: p.start, end: p.start }).replace(/ \d{4}$/, '')}</text>)}
          </g>
          {at !== null && <line x1={x(at)} x2={x(at)} y1={head} y2={height} stroke="var(--muted-foreground)" />}
          {[...lines].reverse().map(({ id, color, now, before, part }) => {
            const place = ([n, v]: [number, number]) => `${x(n)},${y(part(v))}`
            const run = (r: [number, number][], old: boolean) => (r.length > 1
              ? <polyline key={`${old}${r[0]![0]}`} points={r.map(place).join(' ')} fill="none" stroke={color} strokeWidth={old ? 1.25 : 2} strokeDasharray={old ? DASH : undefined} opacity={old ? 0.65 : 1} strokeLinejoin="round" />
              : <circle key={`${old}${r[0]![0]}`} cx={x(r[0]![0])} cy={y(part(r[0]![1]))} r="2.5" fill={color} opacity={old ? 0.65 : 1} />)
            const value = at === null ? null : now[at]
            return (
              <g key={id} data-line={id}>
                {stretches(before).map((r) => run(r, true))}
                {stretches(now.map((v, n) => (points[n]!.changing ? null : v))).map((r) => run(r, false))}
                {points.map((p, n) => {
                  const [a, b] = [now[n - 1], now[n]]
                  if (!p.changing || b == null) return null
                  if (a == null) return now[n + 1] == null && <circle key={p.start} data-changing cx={x(n)} cy={y(part(b))} r="2.5" fill={color} />
                  return <polyline key={p.start} data-changing points={`${place([n - 1, a])} ${place([n, b])}`} fill="none" stroke={color} strokeWidth="2" strokeDasharray="1 5" strokeLinecap="round" />
                })}
                {at !== null && value != null && <circle cx={x(at)} cy={y(part(value))} r="4.5" fill={color} stroke="var(--panel)" strokeWidth="2" />}
              </g>
            )
          })}
        </svg>
      )}
      {tip && at !== null && (
        <Tip x={x(at)} width={width}>
          <table className="tabular-nums">
            <thead className="text-muted-foreground"><tr><td /><th className="pl-4 text-right font-normal">{named(tip)}</th>{was(tip) && <th className="pl-4 text-right font-normal">{was(tip)}</th>}</tr></thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.id}>
                  <td><span className="flex items-center gap-2"><Mark color={l.color} />{l.label}</span></td>
                  <td className="pl-4 text-right font-semibold">{tip.missing ? 'Missing' : l.shown(l.now[at]!)}</td>
                  {was(tip) && <td className="pl-4 text-right text-muted-foreground">{l.shown(l.before[at] ?? null)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
          {tip.changing && <span className="block text-muted-foreground">May still change</span>}
          {tip.part && tip.start !== tip.end && <span className="block text-muted-foreground">Some days are missing</span>}
        </Tip>
      )}
      <span className="sr-only" aria-live="polite">{tip && at !== null ? say(tip, at) : ''}</span>
    </div>
  )
}
