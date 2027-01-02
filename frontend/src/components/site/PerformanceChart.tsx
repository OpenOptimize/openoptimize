// One plot, and a tile for each figure that turns its line on or off, as Search Console's own chart has.
// Lines from other sources can join, each on its own scale (docs/decisions/0226).
import { useContext, useState } from 'react'
import { Link } from 'react-router'
import { Check } from 'lucide-react'
import type { Measure } from '@/lib/sites'
import type { ChartPoint, DayRange, Numbers } from '@/lib/types'
import { Moved, Uneven } from './bits'
import { SearchPicture, type Subject } from './ChartPicture'
import { apart, MOST, searchLine, type ChartLine } from './chartLines'
import { dateLabels, named, stretches, Tip, useWidth } from './LineChart'
import { MarkLayer, MarkLines, MarksBar, useMarks } from './Marks'

const DASH = '5 4'
const color = (line: ChartLine) => `var(--${line.tone})`
/** Short enough for beside a figure. */
const brief = (source: string) => source.replace(/^Google (?=Search Console)/, '')
/** One Google may still change is drawn dotted, and has nothing beside it. */
type Drawn = ChartPoint & { changing?: boolean }

function Mark({ color, dashed }: { color: string; dashed?: boolean }) {
  return <svg aria-hidden width="16" height="4" className="flex-none"><line x1="0" x2="16" y1="2" y2="2" stroke={color} strokeWidth={dashed ? 1.5 : 2.5} strokeDasharray={dashed ? DASH : undefined} /></svg>
}

type Props = {
  measures: Measure[]
  now: Numbers
  before: Numbers | null
  points: ChartPoint[]
  changing?: (Numbers & { day: string })[]
  period: DayRange
  compared: DayRange | null
  height: number
  small?: boolean
  /** What a picture of this chart says it is of. */
  subject: Subject
  /** Lines from other sources, and which lines are on to begin with. */
  others?: ChartLine[]
  first?: string[]
  /** The screen these figures come from. */
  more?: string
}

export function PerformanceChart({ measures, now, before, points, changing = [], period, compared, height, small = false, subject, others = [], first = ['clicks', 'impressions'], more }: Props) {
  const [on, setOn] = useState(first)
  const uneven = useContext(Uneven)
  const all: Drawn[] = [
    ...points,
    ...changing.map(({ day, ...figures }) => ({ start: day, end: day, now: figures, before: null, before_start: null, before_end: null, part: false, changing: true })),
  ]
  const every = [...measures.map((m) => searchLine(m, now, before, all, uneven, subject.source)), ...others]
  const live = on.filter((key) => every.some((l) => l.key === key))
  // A kind of search without a position can leave nothing on.
  const keys = live.length ? live : every.slice(0, 1).map((l) => l.key)
  const drawn = apart(every.filter((l) => keys.includes(l.key)))
  const flip = (key: string) => {
    // Past the most that can be told apart, the one that has been on longest goes.
    const next = keys.includes(key) ? keys.filter((x) => x !== key) : [...keys, key].slice(-MOST)
    if (next.length) setOn(next)
  }
  const mixed = others.length > 0
  const columns = small ? 'grid-cols-2' : every.length % 3 && every.length !== 5 ? 'grid-cols-2 @min-[640px]:grid-cols-4' : 'grid-cols-3 max-sm:grid-cols-2'
  // An odd number leaves a gap at two to a row, so the last takes the whole of one.
  const odd = every.length % 2 === 1 && every.length > 1
  const wide = !odd ? '' : small ? 'col-span-2' : 'max-sm:col-span-2'
  return (
    <section aria-label="Performance" className="min-w-0 overflow-hidden rounded-[12px] border">
      <div className={`grid gap-px border-b bg-border ${columns}`}>
        {every.map((line, n) => {
          const yes = drawn.find((l) => l.key === line.key)
          const ink = yes && color(yes)
          return (
            <button key={line.key} aria-pressed={!!yes} onClick={() => flip(line.key)} className={`min-w-0 px-4 py-3 text-left ${n === every.length - 1 ? wide : ''} ${yes ? 'bg-panel' : 'bg-muted text-muted-foreground hover:text-foreground'}`} style={{ boxShadow: yes ? `inset 0 3px 0 ${ink}` : undefined }}>
              <span className="flex items-center gap-2 text-[12.5px] font-medium">
                <span aria-hidden className={`grid size-4 flex-none place-items-center rounded-[4px] ${yes ? '' : 'border border-muted-foreground'}`} style={yes ? { background: ink, color: 'var(--panel)' } : undefined}>{yes && <Check className="size-3" strokeWidth={3} />}</span>
                <span className="truncate">{small || mixed ? line.name : line.total}</span>
              </span>
              {mixed && <span className="block truncate text-[12.5px] text-muted-foreground"><span className="sr-only">, </span>{brief(line.source)}</span>}
              <span className="mt-1 flex flex-wrap items-baseline gap-x-2">
                <span className="text-[24px] font-bold leading-tight tracking-[-0.03em] tabular-nums">{line.figure.value}</span>
                {line.figure.change && <Moved change={line.figure.change} />}
              </span>
            </button>
          )
        })}
      </div>
      <div className="px-4 pb-3 pt-3">
        <Plot lines={drawn} points={all} height={height} mixed={mixed} />
        <div className={`mt-1 flex items-start gap-x-2 ${small ? 'flex-wrap' : ''}`}>
          <div className={`flex min-h-[30px] min-w-0 flex-wrap ${small ? 'w-full' : 'flex-1'} items-center gap-x-5 gap-y-1 text-[12.5px] text-muted-foreground`}>
            {(compared || changing.length > 0) && <span className="flex items-center gap-2"><Mark color="currentColor" />{named(period)}</span>}
            {compared && <span className="flex items-center gap-2"><Mark color="currentColor" dashed />{named(compared)}</span>}
            {changing.length > 0 && <span className="flex items-center gap-2"><svg aria-hidden width="16" height="4" className="flex-none"><line x1="1" x2="16" y1="2" y2="2" stroke="currentColor" strokeWidth="2" strokeDasharray="1 5" strokeLinecap="round" /></svg>May still change</span>}
          </div>
          {more && <Link to={more} aria-label="See all: Performance" className="mr-auto flex min-h-[30px] items-center text-[12.5px] text-muted-foreground hover:text-foreground max-sm:min-h-10">See all</Link>}
          <MarksBar />
          <SearchPicture subject={subject} measures={measures.filter((m) => keys.includes(m))} others={others.filter((l) => keys.includes(l.key))} now={now} before={before} points={all} changing={changing.length} period={period} compared={compared} />
        </div>
      </div>
    </section>
  )
}

/** Each line keeps to its own scale. One or two are labeled at the sides, and with more the pointer reads them. */
function Plot({ lines, points, height, mixed }: { lines: ChartLine[]; points: Drawn[]; height: number; mixed: boolean }) {
  const [box, width] = useWidth()
  const [at, setAt] = useState<number | null>(null)
  const name = (l: ChartLine) => (mixed ? `${l.name}, ${brief(l.source)}` : l.name)
  const ticks = (l: ChartLine) => [l.top, (l.top + l.bottom) / 2, l.bottom]
  const sides = lines.length < 3 ? lines : []
  const room = (side: (typeof lines)[number] | undefined) => (side ? Math.max(...ticks(side).map((t) => side.tick(t).length)) * 6.8 + 12 : 4)
  const [left, right] = [room(sides[0]), room(sides[1])]
  const head = sides.length ? 24 : 8
  const end = points.length - 1
  const step = end > 0 ? (width - left - right) / end : 0
  const x = (n: number) => left + step * n
  const under = (across: number) => Math.min(end, Math.max(0, Math.round((across - left) / (step || 1))))
  const marks = useMarks(points, step)
  const y = (part: number) => head + (height - head) * part
  const { thin, labeled } = dateLabels(points.length, width - left - right)
  const tip = at === null ? undefined : points[at]
  const move = (by: number) => setAt((n) => Math.min(end, Math.max(0, (n ?? (by > 0 ? -1 : points.length)) + by)))
  const was = (p: Drawn) => (p.before_start && p.before_end ? named({ start: p.before_start, end: p.before_end }) : '')
  if (!points.length) return null
  const say = (p: Drawn, n: number) => `${named(p)}: ${p.now || mixed ? lines.map((l) => `${name(l)} ${l.show(l.values[n] ?? null)}${was(p) ? `, was ${l.show(l.before[n] ?? null)}` : ''}`).join('. ') : 'missing'}${p.changing ? '. May still change' : ''}`
  return (
    <div ref={box} className="relative" style={{ minHeight: height + 20 }} onPointerLeave={() => setAt(null)}>
      {width > 0 && (
        <svg
          width={width} height={height + 20} viewBox={`0 0 ${width} ${height + 20}`} tabIndex={0} role="img" className="block rounded-md"
          aria-label={`${lines.map(name).join(', ')}, ${named({ start: points[0]!.start, end: points[end]!.end })}. Use the arrow keys to read each point.${marks.hint}`}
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
          {[0, 0.5, 1].map((part) => <line key={part} x1={left} x2={width - right} y1={y(part)} y2={y(part)} stroke="var(--border)" />)}
          <g fontSize="11" fill="var(--muted-foreground)">
            {sides.map((l, side) => (
              <g key={l.key}>
                <text x={side ? width : 0} y={11} textAnchor={side ? 'end' : 'start'}>{name(l)}</text>
                {ticks(l).map((t, n) => <text key={n} x={side ? width : left - 8} y={y(n / 2) + 4} textAnchor="end">{l.tick(t)}</text>)}
              </g>
            ))}
            {points.map((p, n) => labeled(n) && <text key={p.start} x={x(n)} y={height + 16} textAnchor={n === 0 ? 'start' : thin ? 'end' : 'middle'}>{named({ start: p.start, end: p.start }).replace(/ \d{4}$/, '')}</text>)}
          </g>
          {at !== null && <line x1={x(at)} x2={x(at)} y1={head} y2={height} stroke="var(--muted-foreground)" />}
          {[...lines].reverse().map((l) => {
            const { values: now, before } = l
            const ink = color(l)
            const part = (v: number) => (v - l.top) / (l.bottom - l.top)
            const place = ([n, v]: [number, number]) => `${x(n)},${y(part(v))}`
            const run = (r: [number, number][], old: boolean) => (r.length > 1
              ? <polyline key={`${old}${r[0]![0]}`} points={r.map(place).join(' ')} fill="none" stroke={ink} strokeWidth={old ? 1.25 : 2} strokeDasharray={old ? DASH : undefined} opacity={old ? 0.65 : 1} strokeLinejoin="round" />
              : <circle key={`${old}${r[0]![0]}`} cx={x(r[0]![0])} cy={y(part(r[0]![1]))} r="2.5" fill={ink} opacity={old ? 0.65 : 1} />)
            const value = at === null ? null : now[at]
            return (
              <g key={l.key} data-line={l.key}>
                {stretches(before).map((r) => run(r, true))}
                {stretches(now.map((v, n) => (points[n]!.changing ? null : v))).map((r) => run(r, false))}
                {points.map((p, n) => {
                  const [a, b] = [now[n - 1], now[n]]
                  return p.changing && a != null && b != null && <polyline key={p.start} data-changing points={`${place([n - 1, a])} ${place([n, b])}`} fill="none" stroke={ink} strokeWidth="2" strokeDasharray="1 5" strokeLinecap="round" />
                })}
                {at !== null && value != null && <circle cx={x(at)} cy={y(part(value))} r="4.5" fill={ink} stroke="var(--panel)" strokeWidth="2" />}
              </g>
            )
          })}
          <MarkLayer placed={marks.placed} x={x} step={step} foot={height} />
        </svg>
      )}
      {tip && at !== null && (
        <Tip x={x(at)} width={width}>
          <table className="tabular-nums">
            <thead className="text-muted-foreground"><tr><td /><th className="pl-4 text-right font-normal">{named(tip)}</th>{was(tip) && <th className="pl-4 text-right font-normal">{was(tip)}</th>}</tr></thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.key}>
                  <td><span className="flex items-center gap-2"><Mark color={color(l)} />{name(l)}</span></td>
                  <td className="pl-4 text-right font-semibold">{tip.now || l.values[at] != null ? l.show(l.values[at] ?? null) : 'Missing'}</td>
                  {was(tip) && <td className="pl-4 text-right text-muted-foreground">{l.show(l.before[at] ?? null)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
          {tip.changing && <span className="block text-muted-foreground">May still change</span>}
          {tip.part && tip.start !== tip.end && <span className="block text-muted-foreground">Some days are missing</span>}
          <MarkLines marks={marks.at(at)} point={tip} />
        </Tip>
      )}
      <span className="sr-only" aria-live="polite">{tip && at !== null ? say(tip, at) + marks.say(at) : ''}</span>
    </div>
  )
}
