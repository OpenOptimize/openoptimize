// Every day as a square, a week to a column, darkest on the busiest. See decision 0155.
import { useLayoutEffect, useRef, useState, type MouseEvent } from 'react'
import { Tip } from '@/components/site/LineChart'
import { count, dayName } from '@/lib/sites'
import type { ReportDays } from '@/lib/types'

const DAY = 86_400_000
const ROWS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const LEFT = 30
const HEAD = 18
/** The least a square can be and still be pointed at. With more weeks than fit, it scrolls. */
const LEAST = 12
const MOST = 18
const ink = (part: number) => `color-mix(in oklab, var(--foreground) ${Math.round(6 + part * 84)}%, var(--panel))`

/** What the darkest stands for: 1 day in 20 is above it, so that one odd day doesn't make the rest pale. */
export function darkest(values: (number | null)[]): number {
  const known = values.filter((v): v is number => v !== null).sort((a, b) => a - b)
  return Math.max(1, known[Math.floor((known.length - 1) * 0.95)] ?? 1)
}

export function Calendar({ days: { title, start, values } }: { days: ReportDays }) {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [scrolled, setScrolled] = useState(0)
  const [at, setAt] = useState<number | null>(null)
  const first = Date.parse(start)
  // Weeks start on a Monday.
  const before = (new Date(first).getUTCDay() + 6) % 7
  const weeks = Math.ceil((before + values.length) / 7)
  const each = Math.max(LEAST, Math.min(MOST, Math.floor((width - LEFT) / weeks)))
  useLayoutEffect(() => {
    const node = box.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => setWidth(node.clientWidth))
    observer.observe(node)
    setWidth(node.clientWidth)
    return () => observer.disconnect()
  }, [])
  // The newest first, which is on the right.
  useLayoutEffect(() => { if (box.current) box.current.scrollLeft = box.current.scrollWidth }, [width, weeks])
  const top = darkest(values)
  const end = values.length - 1
  const day = (n: number) => new Date(first + n * DAY).toISOString().slice(0, 10)
  const place = (n: number) => ({ x: LEFT + Math.floor((before + n) / 7) * each, y: HEAD + ((before + n) % 7) * each })
  const said = (n: number) => (values[n] == null ? 'Missing' : `${count(values[n])} ${values[n] === 1 ? title.toLowerCase().replace(/s$/, '') : title.toLowerCase()}`)
  const named = (n: number) => `${ROWS[(before + n) % 7]} ${dayName(day(n), true)}`
  const show = (n: number) => {
    setAt(n)
    const node = box.current
    if (!node) return
    const { x } = place(n)
    if (x < node.scrollLeft + LEFT) node.scrollLeft = x - LEFT
    else if (x + each > node.scrollLeft + node.clientWidth) node.scrollLeft = x + each - node.clientWidth
  }
  const point = (e: MouseEvent) => {
    const { offsetX: x, offsetY: y } = e.nativeEvent
    const n = Math.floor((x - LEFT) / each) * 7 + Math.floor((y - HEAD) / each) - before
    setAt(x >= LEFT && y >= HEAD && y < HEAD + each * 7 && n >= 0 && n <= end ? n : null)
  }
  const months = values.flatMap((_, n) => (day(n).endsWith('-01') && place(n).x + 30 < LEFT + weeks * each ? [n] : []))
  return (
    <figure>
      <figcaption className="mb-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-muted-foreground">
        <span>{title} a day</span>
        <span className="flex items-center gap-1">0 {[0, 0.25, 0.5, 0.75, 1].map((n) => <span key={n} aria-hidden className="size-2.5 rounded-[2px]" style={{ background: ink(n) }} />)} {count(top)} or more</span>
        {values.includes(null) && <span className="flex items-center gap-1.5"><span aria-hidden className="size-2.5 rounded-[2px] border" />Missing</span>}
      </figcaption>
      <div className="relative" onPointerLeave={() => setAt(null)}>
        <div ref={box} className="overflow-x-auto" style={{ minHeight: HEAD + each * 7 }} onScroll={(e) => setScrolled(e.currentTarget.scrollLeft)}>
          {width > 0 && (
            <svg
              width={LEFT + weeks * each} height={HEAD + each * 7} tabIndex={0} role="img" className="block rounded-md"
              aria-label={`${title} a day, ${dayName(day(0), true)} to ${dayName(day(end), true)}. Use the arrow keys to read each day.`}
              onBlur={() => setAt(null)}
              onKeyDown={(e) => {
                const by = { ArrowRight: 7, ArrowLeft: -7, ArrowDown: 1, ArrowUp: -1 }[e.key]
                if (!by) return
                e.preventDefault()
                show(at === null ? end : Math.min(end, Math.max(0, at + by)))
              }}
              onPointerMove={point}
              // A tap ends by leaving, and only then is a click.
              onClick={point}
            >
              {ROWS.map((name, n) => n % 2 === 0 && <text key={name} x={0} y={HEAD + each * n + each / 2 + 4} fontSize="11" fill="var(--muted-foreground)">{name}</text>)}
              {months.map((n) => <text key={n} x={place(n).x} y={11} fontSize="11" fill="var(--muted-foreground)">{new Date(first + n * DAY).toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })}</text>)}
              {values.map((value, n) => {
                const { x, y } = place(n)
                const size = each - 2
                return value === null
                  ? <rect key={n} x={x + 0.5} y={y + 0.5} width={size - 1} height={size - 1} rx="2" fill="none" stroke="var(--border)" />
                  : <rect key={n} x={x} y={y} width={size} height={size} rx="2" fill={ink(Math.min(1, value / top))} />
              })}
              {at !== null && <rect x={place(at).x - 1} y={place(at).y - 1} width={each} height={each} rx="3" fill="none" stroke="var(--brand)" strokeWidth="2" />}
            </svg>
          )}
        </div>
        {at !== null && <Tip x={place(at).x + each / 2 - scrolled} width={width}><span className="block">{named(at)}</span><b className="font-semibold tabular-nums text-foreground">{said(at)}</b></Tip>}
        <span className="sr-only" aria-live="polite">{at === null ? '' : `${named(at)}: ${said(at)}`}</span>
      </div>
    </figure>
  )
}
