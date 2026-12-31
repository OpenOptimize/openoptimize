// A line small enough for a table. The figures beside it say the same in numbers, so it is hidden from screen readers.
import { stretches } from './LineChart'

const [WIDE, HIGH, EDGE] = [100, 32, 2]

/** Clicks over the dates shown, from nought, over the dates compared with. A missing day breaks the line. */
export function Spark({ now, before, className = '' }: { now: (number | null)[]; before: (number | null)[]; className?: string }) {
  const known = [...now, ...before].filter((v): v is number => v !== null)
  if (!now.some((v) => v !== null)) return null
  const top = Math.max(1, ...known)
  const x = (n: number) => (now.length > 1 ? (n / (now.length - 1)) * WIDE : WIDE / 2)
  const y = (v: number) => EDGE + (HIGH - EDGE * 2) * (1 - v / top)
  const lines = (values: (number | null)[], color: string, width: number) => stretches(values).map((run) => {
    // One day alone is a line of no length, which round ends draw as a dot.
    const points = (run.length > 1 ? run : [run[0]!, run[0]!]).map(([n, v]) => `${x(n)},${y(v)}`).join(' ')
    return <polyline key={run[0]![0]} points={points} fill="none" stroke={color} strokeWidth={width} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
  })
  return (
    <svg aria-hidden viewBox={`0 0 ${WIDE} ${HIGH}`} preserveAspectRatio="none" className={`block h-8 overflow-visible ${className}`}>
      {lines(before, 'var(--muted-foreground)', 1)}
      {lines(now, 'var(--brand)', 1.75)}
    </svg>
  )
}
