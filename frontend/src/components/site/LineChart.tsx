// One figure over time, beside the period it is compared with.
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { dayName, daysName, MEASURES, shown, valueOf, type Measure } from '@/lib/sites'
import type { ChartPoint, DayRange } from '@/lib/types'
import { MarkLayer, MarkLines, useMarks } from './Marks'

const NOW = 'var(--brand)'
const BEFORE = 'var(--muted-foreground)'
const HEAD = 6

/** The least round number at or above `max` that halves into a round one. */
export function roundUp(max: number): number {
  if (max <= 4) return 4
  const power = 10 ** Math.floor(Math.log10(max))
  return [1, ...(power >= 100 ? [1.5] : []), 2, 4, 6, 8, 10].map((n) => n * power).find((n) => n >= max)!
}

/** Unbroken stretches of points that have a figure. A missing day breaks the line rather than reading as nought. */
export function stretches(values: (number | null)[]): [number, number][][] {
  const found: [number, number][][] = []
  values.forEach((value, n) => {
    if (value === null) return
    const last = found.at(-1)
    if (last && last.at(-1)![0] === n - 1) last.push([n, value])
    else found.push([[n, value]])
  })
  return found
}

/** From the best at the top. Position 1 is best, so that scale runs upside down and keeps close to the figures. */
export function scaleOf(values: number[], of: Measure): { low: number; high: number } {
  if (of !== 'position') return { low: 0, high: roundUp(Math.max(1, ...values)) }
  const low = values.length ? Math.max(1, Math.floor(Math.min(...values))) : 1
  const high = Math.ceil(Math.max(low + 2, ...values))
  return { low, high: high + ((high - low) % 2) }
}

export function useWidth() {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => setWidth(node.clientWidth))
    observer.observe(node)
    setWidth(node.clientWidth)
    return () => observer.disconnect()
  }, [])
  return [box, width] as const
}

/** Which dates there is room to write under a chart. */
export function dateLabels(points: number, room: number) {
  const every = Math.max(1, Math.ceil(points / Math.max(2, Math.floor(room / 84))))
  // Too narrow for a row of dates: only the first and the last.
  const thin = room < 180
  const gap = points > 1 ? room / (points - 1) : 0
  return { thin, labeled: (n: number) => (thin ? n === 0 || n === points - 1 : n % every === 0 && room - gap * n > 22) }
}

export const named = (p: DayRange) => daysName(p.start, p.end)

export function LineChart({ points, of, height = 120, label }: { points: ChartPoint[]; of: Measure; height?: number; label?: string }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const now = points.map((p) => p.now && valueOf(p.now, of))
  const before = points.map((p) => p.before && valueOf(p.before, of))
  const { low, high } = scaleOf([...now, ...before].filter((v): v is number => v !== null), of)
  const ticks = [low, (low + high) / 2, high]
  const tick = (n: number) => (of === 'ctr' ? `${n}%` : n.toLocaleString('en-AU'))
  const left = 10 + Math.max(...ticks.map((t) => tick(t).length)) * 6.8 + (of === 'ctr' ? 5 : 0)
  const end = points.length - 1
  const step = end > 0 ? (width - left - 8) / end : 0
  const x = (n: number) => left + step * n
  const under = (across: number) => Math.min(end, Math.max(0, Math.round((across - left) / (step || 1))))
  const marks = useMarks(points, step)
  const y = (value: number) => {
    const part = (value - low) / (high - low)
    return HEAD + (height - HEAD) * (of === 'position' ? part : 1 - part)
  }
  const line = (values: (number | null)[], color: string, stroke: number) => stretches(values).map((run) => (
    run.length > 1
      ? <polyline key={run[0]![0]} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke={color} strokeWidth={stroke} strokeLinejoin="round" strokeLinecap="round" />
      : <circle key={run[0]![0]} cx={x(run[0]![0])} cy={y(run[0]![1])} r="2.5" fill={color} />
  ))
  const { thin, labeled } = dateLabels(points.length, width - left - 8)
  const tip = at === null ? undefined : points[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  const said = (value: number | null | undefined, p: ChartPoint) => (p.now === null ? 'Missing' : of === 'position' && !p.now.impressions ? 'Not shown' : shown(value ?? null, of))
  if (!points.length) return null
  return (
    <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
      {width > 0 && (
        <svg
          width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
          aria-label={`${label ?? MEASURES[of]}, ${named({ start: points[0]!.start, end: points[end]!.end })}. Use the arrow keys to read each point.${marks.hint}`}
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
              <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted-foreground)">{tick(t)}</text>
            </g>
          ))}
          {at !== null && <line x1={x(at)} x2={x(at)} y1={HEAD} y2={height} stroke="var(--muted-foreground)" />}
          {line(before, BEFORE, 1.5)}
          {line(now, NOW, 2)}
          {at !== null && before[at] !== null && <circle cx={x(at)} cy={y(before[at]!)} r="3.5" fill={BEFORE} stroke="var(--panel)" strokeWidth="2" />}
          {at !== null && now[at] !== null && <circle cx={x(at)} cy={y(now[at]!)} r="4.5" fill={NOW} stroke="var(--panel)" strokeWidth="2" />}
          {points.map((p, n) => labeled(n) && (
            <text key={p.start} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'} fontSize="11" fill="var(--muted-foreground)">{dayName(p.start)}</text>
          ))}
          <MarkLayer placed={marks.placed} x={x} step={step} foot={height} />
        </svg>
      )}
      {tip && at !== null && (
        <Tip x={x(at)} width={width}>
          <Key color={NOW} value={said(now[at], tip)}>{named(tip)}</Key>
          {tip.before && tip.before_start && tip.before_end && <Key color={BEFORE} value={shown(before[at] ?? null, of)}>{named({ start: tip.before_start, end: tip.before_end })}</Key>}
          {tip.part && tip.start !== tip.end && <span className="block text-muted-foreground">Some days are missing</span>}
          <MarkLines marks={marks.at(at)} point={tip} />
        </Tip>
      )}
      <span className="sr-only" aria-live="polite">
        {tip && at !== null ? `${named(tip)}: ${said(now[at], tip)}${tip.before && tip.before_start && tip.before_end ? `. ${named({ start: tip.before_start, end: tip.before_end })}: ${shown(before[at] ?? null, of)}` : ''}${marks.say(at)}` : ''}
      </span>
    </div>
  )
}

/** Beside the point, or against the far edge on a chart too narrow to hold it there. */
const beside = (x: number, width: number) => {
  const after = x <= width / 2
  if (width < 480) return { maxWidth: width, ...(after ? { right: 0 } : { left: 0 }) }
  return after ? { left: x + 12 } : { right: width - x + 12 }
}

export function Tip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  return (
    <div className="pointer-events-none absolute top-0 z-10 w-max rounded-lg bg-popover px-2.5 py-2 text-[12.5px] shadow-md ring-1 ring-foreground/10" style={beside(x, width)}>
      {children}
    </div>
  )
}

function Key({ color, value, children }: { color: string; value?: string; children: ReactNode }) {
  return (
    <span className="flex items-center gap-2 text-muted-foreground">
      <span aria-hidden className="h-0.5 w-3.5 flex-none rounded-full" style={{ background: color }} />
      {children}
      {value !== undefined && <b className="ml-auto pl-3 font-semibold tabular-nums text-foreground">{value}</b>}
    </span>
  )
}

/** Said once for every chart below it: which line is which, and the exact dates. */
export function Legend({ period, before }: { period: DayRange; before: DayRange | null }) {
  if (!before) return null
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-[12.5px]">
      <Key color={NOW}>{named(period)}</Key>
      <Key color={BEFORE}>{named(before)}</Key>
    </div>
  )
}
