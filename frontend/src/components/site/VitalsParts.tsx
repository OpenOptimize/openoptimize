// The three Core Web Vitals of one address, and how one of them went over the weeks (decision 0199).
import { useState } from 'react'
import { plusDays } from '@/lib/days'
import { dayName, daysName } from '@/lib/sites'
import type { Vitals, VitalsMetric, VitalsRating, VitalsState, VitalsWeek } from '@/lib/types'
import { figure, METRIC_KEYS, METRICS, part, RATINGS, STATES } from '@/lib/vitals'
import { Explain } from './Explain'
import { dateLabels, stretches, Tip, useWidth } from './LineChart'

export const dot = (rating: VitalsRating) => (rating ? <span aria-hidden className={`size-1.5 flex-none rounded-full ${RATINGS[rating][1]}`} /> : null)
export const tone = (state: VitalsState) => (state === 'passes' ? 'text-good' : state === 'fails' ? 'text-over' : 'text-muted-foreground')

/** Each figure with how it rates. Picking one shows it over time. */
export function Three({ of, picked, pick }: { of: Vitals; picked: VitalsMetric; pick: (metric: VitalsMetric) => void }) {
  return (
    <div className="grid grid-cols-3 gap-2" role="group" aria-label="Figures">
      {METRIC_KEYS.map((m) => {
        const rating = of.ratings[m]
        const spread = of.spread[m]
        return (
          <button key={m} aria-pressed={picked === m} onClick={() => pick(m)} className={`flex min-w-0 flex-col rounded-[10px] border p-2.5 text-left ${picked === m ? 'bg-muted' : 'hover:bg-muted'}`}>
            <span className="block text-[12.5px] text-muted-foreground">{METRICS[m].name}</span>
            <b className="block text-[17px] font-semibold tracking-[-0.02em] tabular-nums">{figure(m, of[m])}</b>
            <span className="flex items-start gap-1.5 text-[12.5px]">{rating && <span className="flex h-[1.5em] items-center">{dot(rating)}</span>}<span className="mb-2">{rating ? RATINGS[rating][0] : 'No data'}</span></span>
            {spread && spread.length === 3 && (
              <span aria-hidden title={`${part(spread[0]!, 1)} of visits were good`} className="mt-auto flex h-1 flex-none gap-px overflow-hidden rounded-full">
                {(['good', 'improve', 'poor'] as const).map((r, n) => <span key={r} className={RATINGS[r][1]} style={{ width: `${spread[n]! * 100}%` }} />)}
              </span>
            )}
            {spread && spread.length === 3 && <span className="sr-only">, {part(spread[0]!, 1)} of visits were good</span>}
          </button>
        )
      })}
    </div>
  )
}

export function AboutFigures() {
  return (
    <Explain of="these figures">
      {METRIC_KEYS.map((m) => <p key={m}><b className="font-semibold">{METRICS[m].name}</b> ({METRICS[m].full}): {METRICS[m].says} Good is {figure(m, METRICS[m].good)} or less.</p>)}
      <p>Each is what three in four visits were at least as good as, from people using Chrome over 28 days. The bar shows how many visits were good, middling and poor.</p>
    </Explain>
  )
}

/** Every week from the first to the last, so one Google left out is a gap and not a straight line. */
export function everyWeek(weeks: VitalsWeek[]): { day: string; found: VitalsWeek | null }[] {
  if (!weeks.length) return []
  const by = new Map(weeks.map((w) => [w.day, w]))
  const all = new Set(by.keys())
  for (let day = weeks[0]!.day; day < weeks.at(-1)!.day; day = plusDays(day, 7)) all.add(day)
  return [...all].sort().map((day) => ({ day, found: by.get(day) ?? null }))
}

/** The least round number that has room for the figures and the line where good ends. */
function top(metric: VitalsMetric, values: number[]): number {
  const step = { lcp: 1000, inp: 100, cls: 0.05 }[metric]
  const steps = Math.ceil(Math.max(METRICS[metric].good * 1.2, ...values) / step)
  return Number(((steps + (steps % 2)) * step).toFixed(2))
}

const HEAD = 6
export function VitalsChart({ weeks, metric, height }: { weeks: VitalsWeek[]; metric: VitalsMetric; height: number }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const points = everyWeek(weeks)
  const values = points.map((p) => p.found && p.found[metric])
  const known = values.filter((v): v is number => v !== null)
  const { name, good } = METRICS[metric]
  if (known.length < 2) return null
  const high = top(metric, known)
  const ticks = [0, high / 2, high]
  const tick = (n: number) => (metric === 'lcp' ? `${n / 1000} s` : metric === 'inp' ? `${n} ms` : String(Number(n.toFixed(3))))
  const left = 12 + Math.max(...ticks.map((t) => tick(t).length)) * 6.8
  const end = points.length - 1
  const step = (width - left - 8) / end
  const x = (n: number) => left + step * n
  const y = (value: number) => HEAD + (height - HEAD) * (1 - value / high)
  const { thin, labeled } = dateLabels(points.length, width - left - 8)
  const tip = at === null ? undefined : points[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  const span = (day: string) => daysName(plusDays(day, -27), day)
  const said = (n: number) => (values[n] === null || values[n] === undefined ? 'No data' : figure(metric, values[n]))
  return (
    <div>
      <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
        {width > 0 && (
          <svg
            width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
            aria-label={`${name} each week, ${dayName(points[0]!.day, true)} to ${dayName(points[end]!.day, true)}. Use the arrow keys to read each week.`}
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
                <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted-foreground)">{tick(t)}</text>
              </g>
            ))}
            <line x1={left} x2={width} y1={y(good)} y2={y(good)} stroke="var(--good)" strokeDasharray="4 4" />
            {at !== null && <line x1={x(at)} x2={x(at)} y1={HEAD} y2={height} stroke="var(--muted-foreground)" />}
            {stretches(values).map((run) => (run.length > 1
              ? <polyline key={run[0]![0]} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke="var(--brand)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              : <circle key={run[0]![0]} cx={x(run[0]![0])} cy={y(run[0]![1])} r="2.5" fill="var(--brand)" />))}
            {at !== null && typeof values[at] === 'number' && <circle cx={x(at)} cy={y(values[at])} r="4.5" fill="var(--brand)" stroke="var(--panel)" strokeWidth="2" />}
            {points.map((p, n) => labeled(n) && <text key={p.day} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'} fontSize="11" fill="var(--muted-foreground)">{dayName(p.day)}</text>)}
          </svg>
        )}
        {tip && at !== null && (
          <Tip x={x(at)} width={width}>
            <span className="block text-muted-foreground">{span(tip.day)}</span>
            <b className="font-semibold tabular-nums">{said(at)}</b>
          </Tip>
        )}
        <span className="sr-only" aria-live="polite">{tip && at !== null ? `${span(tip.day)}: ${said(at)}` : ''}</span>
      </div>
      <p className="mt-1 flex items-center gap-2 text-[12.5px] text-muted-foreground"><span aria-hidden className="w-3.5 border-t border-dashed border-good" />Good up to {figure(metric, good)}</p>
    </div>
  )
}

/** One address on one kind of device: whether it passes, its figures, and how one went. */
export function Figures({ of, height }: { of: Vitals; height: number }) {
  const [metric, setMetric] = useState<VitalsMetric>('lcp')
  const [name, meaning] = STATES[of.state]
  return (
    <>
      <p className="flex items-center"><b className={`text-[15px] font-semibold ${tone(of.state)}`}>{name}</b><Explain of={name}>{meaning}</Explain></p>
      {of.error === 'bad-address' && of.state === 'none' && <p className="text-muted-foreground">Google doesn’t take this address.</p>}
      {of.error === 'no-answer' && <p className="text-muted-foreground">Google didn’t answer the last time. It is asked again tomorrow.</p>}
      {of.last_day && of.first_day && <p className="text-[12.5px] text-muted-foreground">{daysName(of.first_day, of.last_day)}</p>}
      {of.last_day && of.state !== 'none' && <div className="mt-3"><Three of={of} picked={metric} pick={setMetric} /></div>}
      {of.history.length > 1 && (
        <div className="mt-4">
          {of.state === 'none' && <h4 className="mb-2">When Google last had figures</h4>}
          {of.state === 'none' && <div className="seg mb-3" role="group" aria-label="Figure">{METRIC_KEYS.map((m) => <button key={m} aria-pressed={metric === m} onClick={() => setMetric(m)}>{METRICS[m].name}</button>)}</div>}
          <VitalsChart weeks={of.history} metric={metric} height={height} />
        </div>
      )}
    </>
  )
}
