// Requests from crawlers over time: a tile for each kind that turns its line on or off, on one shared scale.
import { useState } from 'react'
import { Check } from 'lucide-react'
import { kindsOf } from '@/lib/crawlers'
import { count } from '@/lib/sites'
import type { ByKind, CrawlerKind, CrawlerPoint } from '@/lib/types'
import { dateLabels, named, roundUp, stretches, Tip, useWidth } from './LineChart'

type Line = { id: string; label: string; color: string; values: (number | null)[] }

export function CrawlerChart({ now, before, points, height, kind = '' }: { now: ByKind | null; before: ByKind | null; points: CrawlerPoint[]; height: number; kind?: string }) {
  const [chosen, setOn] = useState<CrawlerKind[]>(['search', 'ai-answers', 'ai-training'])
  // The others have no figure while only some kinds are asked for, and a zero would look like one.
  const kinds = kindsOf(kind)
  const on = kind ? kinds.map((k) => k.id) : chosen
  const flip = (id: CrawlerKind) => {
    const next = on.includes(id) ? on.filter((k) => k !== id) : [...on, id]
    if (next.length && !kind) setOn(next)
  }
  return (
    <section aria-label="Requests by kind" className="min-w-0 overflow-hidden rounded-[12px] border">
      <div className={`grid gap-px border-b bg-border ${kinds.length === 1 ? '' : kinds.length === 2 ? 'grid-cols-2' : 'grid-cols-2 @min-[560px]:grid-cols-3 @min-[900px]:grid-cols-6'}`}>
        {kinds.map(({ id, label, color, what }) => {
          const yes = on.includes(id)
          return (
            <button key={id} aria-pressed={yes} disabled={!!kind} title={what} onClick={() => flip(id)} className={`min-w-0 px-4 py-3 text-left ${yes ? 'bg-panel' : 'bg-muted text-muted-foreground hover:text-foreground'}`} style={{ boxShadow: yes ? `inset 0 3px 0 ${color}` : undefined }}>
              <span className="flex items-center gap-2 text-[12.5px] font-medium">
                <span aria-hidden className={`grid size-4 flex-none place-items-center rounded-[4px] ${yes ? '' : 'border border-muted-foreground'}`} style={yes ? { background: color, color: 'var(--panel)' } : undefined}>{yes && <Check className="size-3" strokeWidth={3} />}</span>
                <span className="truncate">{label}</span>
              </span>
              <span className="mt-1 flex flex-wrap items-baseline gap-x-2">
                <span className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{now ? count(now[id]) : '–'}</span>
                {before && <span className="whitespace-nowrap text-[12.5px] tabular-nums text-muted-foreground">was {count(before[id])}</span>}
              </span>
            </button>
          )
        })}
      </div>
      <div className="px-4 py-3">
        <CrawlerPlot points={points} height={height} lines={kinds.filter((k) => on.includes(k.id)).map((k) => ({ ...k, values: points.map((p) => p.now && p.now[k.id]) }))} />
      </div>
    </section>
  )
}

export function CrawlerPlot({ points, lines, height }: { points: CrawlerPoint[]; lines: Line[]; height: number }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  if (!points.length) return null
  const high = roundUp(Math.max(1, ...lines.flatMap((l) => l.values).filter((v): v is number => v !== null)))
  const ticks = [high, high / 2, 0]
  const left = Math.max(...ticks.map((t) => count(t).length)) * 6.8 + 12
  const end = points.length - 1
  const step = end > 0 ? (width - left - 8) / end : 0
  const x = (n: number) => left + step * n
  const y = (v: number) => 8 + (height - 8) * (1 - v / high)
  const { thin, labeled } = dateLabels(points.length, width - left - 8)
  const tip = at === null ? undefined : points[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  return (
    <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
      {width > 0 && (
        <svg
          width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
          aria-label={`Requests: ${lines.map((l) => l.label).join(', ')}, ${named({ start: points[0]!.start, end: points[end]!.end })}. Use the arrow keys to read each point.`}
          onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
            e.preventDefault()
            move(e.key === 'ArrowRight' ? 1 : -1)
          }}
          onPointerMove={(e) => setAt(Math.min(end, Math.max(0, Math.round((e.nativeEvent.offsetX - left) / (step || 1)))))}
        >
          <g fontSize="11" fill="var(--muted-foreground)">
            {ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" />
                <text x={left - 8} y={y(t) + 4} textAnchor="end">{count(t)}</text>
              </g>
            ))}
            {points.map((p, n) => labeled(n) && <text key={p.start} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'}>{named({ start: p.start, end: p.start }).replace(/ \d{4}$/, '')}</text>)}
          </g>
          {at !== null && <line x1={x(at)} x2={x(at)} y1={8} y2={height} stroke="var(--muted-foreground)" />}
          {[...lines].reverse().map((l) => {
            const value = at === null ? null : l.values[at]
            return (
              <g key={l.id} data-line={l.id}>
                {stretches(l.values).map((run) => (run.length > 1
                  ? <polyline key={run[0]![0]} points={run.map(([n, v]) => `${x(n)},${y(v)}`).join(' ')} fill="none" stroke={l.color} strokeWidth="2" strokeLinejoin="round" />
                  : <circle key={run[0]![0]} cx={x(run[0]![0])} cy={y(run[0]![1])} r="2.5" fill={l.color} />))}
                {at !== null && value != null && <circle cx={x(at)} cy={y(value)} r="4.5" fill={l.color} stroke="var(--panel)" strokeWidth="2" />}
              </g>
            )
          })}
        </svg>
      )}
      {tip && at !== null && (
        <Tip x={x(at)} width={width}>
          <span className="block text-muted-foreground">{named(tip)}</span>
          {tip.now ? lines.map((l) => (
            <span key={l.id} className="flex items-center gap-2">
              <span aria-hidden className="h-0.5 w-3.5 flex-none rounded-full" style={{ background: l.color }} />{l.label}
              <b className="ml-auto pl-4 font-semibold tabular-nums">{count(l.values[at] ?? 0)}</b>
            </span>
          )) : <span className="block">Nothing came in</span>}
          {tip.part && tip.start !== tip.end && <span className="block text-muted-foreground">Some days are missing</span>}
        </Tip>
      )}
      <span className="sr-only" aria-live="polite">{tip && at !== null ? `${named(tip)}: ${tip.now ? lines.map((l) => `${l.label} ${count(l.values[at] ?? 0)}`).join('. ') : 'nothing came in'}${tip.part && tip.start !== tip.end ? '. Some days are missing' : ''}` : ''}</span>
    </div>
  )
}
