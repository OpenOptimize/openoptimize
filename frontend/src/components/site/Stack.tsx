// Columns over time, each made of the same few parts, from the best at the bottom. See decision 0154.
import { useState } from 'react'
import { dateLabels, named, roundUp, Tip, useWidth } from '@/components/site/LineChart'
import { dayName } from '@/lib/sites'
import type { ReportStack } from '@/lib/types'

const HEAD = 6
/** One ink that fades, as the parts have an order. */
const SHADES = [100, 58, 32, 15]
const shade = (n: number) => `color-mix(in oklab, var(--foreground) ${SHADES[Math.min(n, SHADES.length - 1)]}%, var(--panel))`
const sum = (values: number[]) => values.reduce((n, v) => n + v, 0)

export function Stack({ stack: { title, parts, steps }, height = 150 }: { stack: ReportStack; height?: number }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  if (!steps.length) return null
  const high = roundUp(Math.max(1, ...steps.map((s) => (s.values ? sum(s.values) : 0))))
  const ticks = [0, high / 2, high]
  const left = 10 + high.toLocaleString('en-AU').length * 6.8
  const room = width - left
  const each = room / steps.length
  const bar = Math.max(1, Math.min(44, each - Math.min(4, each * 0.25)))
  const middle = (n: number) => left + each * (n + 0.5)
  const y = (value: number) => HEAD + (height - HEAD) * (1 - value / high)
  const { thin, labeled } = dateLabels(steps.length, room)
  const end = steps.length - 1
  const tip = at === null ? undefined : steps[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : steps.length)) + by)))
  return (
    <figure>
      <figcaption className="mb-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-muted-foreground">
        {parts.map((part, n) => <span key={part} className="flex items-center gap-1.5"><Swatch n={n} />{part}</span>)}
      </figcaption>
      <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
        {width > 0 && (
          <svg
            width={width} height={height + 20} tabIndex={0} role="img" className="block rounded-md"
            aria-label={`${title}, ${named({ start: steps[0]!.start, end: steps[end]!.end })}. Use the arrow keys to read each column.`}
            onBlur={() => setAt(null)}
            onKeyDown={(e) => {
              if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
              e.preventDefault()
              move(e.key === 'ArrowRight' ? 1 : -1)
            }}
            onPointerMove={(e) => setAt(Math.min(end, Math.max(0, Math.floor((e.nativeEvent.offsetX - left) / each))))}
          >
            {ticks.map((t) => (
              <g key={t}>
                <line x1={left} x2={width} y1={y(t)} y2={y(t)} stroke="var(--border)" />
                <text x={left - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted-foreground)">{t.toLocaleString('en-AU')}</text>
              </g>
            ))}
            {at !== null && <rect x={left + each * at} y={HEAD} width={each} height={height - HEAD} fill="var(--muted)" />}
            {steps.map((step, n) => {
              let below = 0
              return step.values?.map((value, part) => {
                const top = y(below + value)
                const tall = y(below) - top
                below += value
                // A line of the page between two parts, but not at the cost of a part too small for one.
                return value > 0 && <rect key={`${step.start} ${part}`} x={middle(n) - bar / 2} y={top} width={bar} height={tall > 2.5 ? tall - 1 : tall} fill={shade(part)} />
              })
            })}
            {steps.map((step, n) => labeled(n) && (
              <text key={step.start} x={thin && n === end ? width : middle(n) - bar / 2} y={height + 16} textAnchor={thin && n === end ? 'end' : 'start'} fontSize="11" fill="var(--muted-foreground)">{dayName(step.start)}</text>
            ))}
          </svg>
        )}
        {tip && at !== null && (
          <Tip x={middle(at)} width={width}>
            <span className="mb-1 block">{named(tip)}</span>
            {tip.values ? (
              <>
                {parts.map((part, n) => <Line key={part} n={n} value={tip.values![n]!}>{part}</Line>).reverse()}
                <Line value={sum(tip.values)}>All</Line>
                {tip.part && <span className="block text-muted-foreground">Some days are missing</span>}
              </>
            ) : <span className="block text-muted-foreground">Too many days are missing</span>}
          </Tip>
        )}
        <span className="sr-only" aria-live="polite">
          {tip ? `${named(tip)}: ${tip.values ? `${sum(tip.values)} in all. ${parts.map((part, n) => `${part}: ${tip.values![n]}`).join('. ')}` : 'too many days are missing'}` : ''}
        </span>
      </div>
    </figure>
  )
}

const Swatch = ({ n }: { n: number }) => <span aria-hidden className="size-2.5 flex-none rounded-[2px]" style={{ background: shade(n) }} />

function Line({ n, value, children }: { n?: number; value: number; children: string }) {
  return (
    <span className="flex items-center gap-2 text-muted-foreground">
      {n === undefined ? <span aria-hidden className="w-2.5" /> : <Swatch n={n} />}
      {children}
      <b className="ml-auto pl-3 font-semibold tabular-nums text-foreground">{value.toLocaleString('en-AU')}</b>
    </span>
  )
}
