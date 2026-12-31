// A button beside any chart that turns it into a picture to copy or download (decision 0230).
import { useContext, useEffect, useId, useRef, useState } from 'react'
import { Copy, Download, ImageDown } from 'lucide-react'
import { Notice } from '@/components/Head'
import { useIcon } from '@/components/SiteIcon'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { download as save } from '@/lib/export'
import { draw, fileName, prepare, readLook, SCALE, SHAPES, spoken, STYLES, titleFor, aboutFor, toPng, type Look, type Picture, type PictureLine, type Tone } from '@/lib/picture'
import { MEASURES, missingSaid, moved, shown, valueOf, type Measure } from '@/lib/sites'
import type { ChartPoint, DayRange, Numbers, SiteSearch } from '@/lib/types'
import { Uneven } from './bits'
import { scaleOf } from './LineChart'

/** What a chart of Search Console figures says of itself. The measures drawn come from the chart. */
/** `old` while the figures are still those of an earlier choice, which `about` no longer describes. */
export type Subject = { title: string; hidden?: string; site: Picture['site']; about?: string[]; hiddenAbout?: string[]; /** What the screen says of the figures, for a picture to say too. */ said?: string[]; old?: boolean; missing?: SiteSearch['missing'] }
type Figures = {
  measures: Measure[]
  now: Numbers
  before: Numbers | null
  points: ChartPoint[]
  changing?: number
  period: DayRange
  compared: DayRange | null
}
const TONES: Record<Measure, Tone> = { clicks: 'brand', impressions: 'foreground', ctr: 'good', position: 'over' }

export function searchPicture({ title, hidden, site, about = [], hiddenAbout, said = [], missing }: Subject, { measures, now, before, points, changing = 0, period, compared }: Figures, uneven: boolean): Picture {
  const tone = (m: Measure): Tone => (measures.length === 1 ? 'brand' : TONES[m])
  return {
    title, hidden, site, about, hiddenAbout, period, compared, changing,
    source: 'Google Search Console',
    notes: [...(missing ? [missingSaid(missing)] : []), ...said, ...notesOn(points, changing, measures)],
    days: points.map((p) => p.start),
    figures: measures.map((m) => {
      const change = before && moved(now, before, m)
      return {
        name: MEASURES[m], value: shown(valueOf(now, m), m), tone: tone(m),
        // As on the screen: more days is not a gain, though a better position still is.
        change: change ? { by: change.by, up: change.better, better: uneven && (m === 'clicks' || m === 'impressions') ? null : change.better, was: change.was } : null,
      }
    }),
    lines: measures.map((m): PictureLine => {
      const values = points.map((p) => p.now && valueOf(p.now, m))
      const was = points.map((p) => p.before && valueOf(p.before, m))
      const { low, high } = scaleOf([...values, ...was].filter((v): v is number => v !== null), m)
      const down = m === 'position'
      return { name: MEASURES[m], tone: tone(m), values, before: was, top: down ? low : high, bottom: down ? high : low, tick: (n) => (m === 'ctr' ? `${n}%` : n.toLocaleString('en-AU')) }
    }),
  }
}

/** What the tooltip says on the screen, for a picture that has none. */
function notesOn(points: ChartPoint[], changing: number, measures: Measure[]): string[] {
  const weekly = points.some((p) => p.start !== p.end)
  const settled = points.slice(0, points.length - changing)
  // A day nobody saw the site has no position. One with nothing beside it in the dates compared is not a gap.
  const gap = settled.some((p) => measures.some((m) => (p.now && valueOf(p.now, m)) === null || (p.before_start !== null && (p.before && valueOf(p.before, m)) === null)))
  const counts = measures.some((m) => m === 'clicks' || m === 'impressions')
  return [
    ...(weekly ? ['Each point is a week.'] : []),
    ...(gap ? ['Gaps have no figures.'] : []),
    // The first can be a week of one day.
    ...(weekly && settled.some((p) => p.part || p.part_before) ? [counts ? 'Some weeks lack days, so counts are low.' : 'Some weeks lack days.'] : []),
  ]
}

export function SearchPicture({ subject, ...figures }: { subject: Subject } & Figures) {
  const uneven = useContext(Uneven)
  return <ChartPicture name={subject.title} disabled={subject.old} picture={() => searchPicture(subject, figures, uneven)} />
}

/** `picture` is only asked for once the dialog opens, and what it showed then stays while it is open. */
export function ChartPicture({ name, disabled = false, picture }: { name: string; disabled?: boolean; picture: () => Picture }) {
  const [open, setOpen] = useState<Picture | null>(null)
  return (
    <>
      <button type="button" className="tool tool-touch flex-none" aria-label={`Make a picture of ${name}`} title="Make a picture" disabled={disabled} onClick={() => setOpen(picture())}><ImageDown aria-hidden className="size-4" /></button>
      <Dialog open={open !== null} onOpenChange={(o) => { if (!o) setOpen(null) }}>
        <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[940px]">
          <DialogHeader className="gap-1 pr-8">
            <DialogTitle className="text-[16px] font-semibold">Share this chart as a picture</DialogTitle>
            <DialogDescription className="text-[13.5px]">It is made in your browser. Nothing is sent anywhere.</DialogDescription>
          </DialogHeader>
          {open && <Maker picture={open} />}
        </DialogContent>
      </Dialog>
    </>
  )
}

const KEPT = 'openoptimize.picture'
const kept = () => {
  try {
    return readLook(localStorage.getItem(KEPT))
  } catch {
    return readLook(null)
  }
}

function Maker({ picture }: { picture: Picture }) {
  const [look, setLook] = useState(kept)
  // Null until someone writes their own, so hiding the site changes the title too.
  const [own, setOwn] = useState<string | null>(null)
  const title = own?.trim() || titleFor(picture, look.hide)
  const { src } = useIcon(picture.site.home)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [drawn, setDrawn] = useState('')
  const [said, setSaid] = useState<{ text: string; bad?: boolean } | null>(null)
  const wanted = JSON.stringify([look, title, src])
  useEffect(() => {
    let current = true
    void prepare([title, picture.site.name, ...aboutFor(picture, look.hide)].join(' '), look.hide ? undefined : src).then((icon) => {
      if (!current || !canvas.current) return
      draw(canvas.current, picture, title, look, icon)
      setDrawn(wanted)
    })
    return () => { current = false }
  }, [picture, title, look, src, wanted])
  const ready = drawn === wanted
  const change = (next: Partial<Look>) => {
    const all = { ...look, ...next }
    setLook(all)
    setSaid(null)
    try {
      localStorage.setItem(KEPT, JSON.stringify(all))
    } catch {
      // Private windows and full storage refuse. It is only kept until the dialog closes.
    }
  }
  const canCopy = typeof ClipboardItem !== 'undefined' && !!navigator.clipboard?.write
  const copy = async () => {
    try {
      // Nothing is waited for first: Safari only allows a copy that starts with the click.
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': toPng(canvas.current!) })])
      setSaid({ text: 'Copied. Paste it into a slide, a document or a message.' })
    } catch {
      setSaid({ text: 'Your browser didn’t allow the copy. Download it instead.', bad: true })
    }
  }
  const download = () => {
    try {
      save(fileName(title, picture, look), toPng(canvas.current!), 'image/png')
      setSaid({ text: 'Downloaded.' })
    } catch (error) {
      setSaid({ text: error instanceof Error ? error.message : 'The picture couldn’t be made.', bad: true })
    }
  }
  const size = SHAPES[look.shape]
  return (
    <div className="grid min-w-0 gap-5 md:grid-cols-[minmax(0,1fr)_248px]">
      <div className="grid min-h-[180px] min-w-0 place-items-center rounded-[12px] bg-muted p-3 md:h-[440px] md:p-5">
        <canvas ref={canvas} role="img" aria-label={spoken(title, picture, look)} data-ready={ready} className="block h-auto max-h-[min(400px,44dvh)] w-auto max-w-full rounded-md shadow-sm" style={{ aspectRatio: `${size.width} / ${size.height}` }} />
      </div>
      <div className="flex min-w-0 flex-col gap-4">
        <label className="flex flex-col gap-1.5">
          <span className="font-medium">Title</span>
          <Input value={own ?? titleFor(picture, look.hide)} maxLength={160} onChange={(e) => { setOwn(e.target.value); setSaid(null) }} className="h-9" />
        </label>
        <Choose name="Shape" value={look.shape} options={Object.entries(SHAPES).map(([id, s]) => [id as Look['shape'], s.name])} set={(shape) => change({ shape })} note={`${size.width * SCALE} × ${size.height * SCALE} pixels`} />
        <Choose name="Style" value={look.style} options={Object.entries(STYLES) as [Look['style'], string][]} set={(style) => change({ style })} />
        <Choose name="Colors" value={look.theme} options={[['light', 'Light'], ['dark', 'Dark']]} set={(theme) => change({ theme })} />
        <Switch label="Hide the site" note={picture.hidden && own === null ? 'Its name, its icon and the title' : 'Its name and icon'} on={look.hide} set={(hide) => change({ hide })} />
        <Switch label="Made with OpenOptimize" note="A small mark in the corner" on={look.mark} set={(mark) => change({ mark })} />
        <div className="mt-auto space-y-2">
          <div className="flex gap-2">
            {canCopy && <button type="button" className="btn h-9! flex-1 justify-center max-sm:h-10!" disabled={!ready} onClick={() => void copy()}><Copy aria-hidden className="size-3.5" />Copy</button>}
            <button type="button" className="flex h-9 flex-1 items-center justify-center gap-1.5 rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40 max-sm:h-10" disabled={!ready} onClick={download}><Download aria-hidden className="size-3.5" />Download</button>
          </div>
          {!canCopy && <p className="text-[12.5px] text-muted-foreground">{window.isSecureContext ? 'This browser can’t copy pictures.' : 'Copying needs OpenOptimize to be on https.'}</p>}
          <div aria-live="polite">{said && (said.bad ? <Notice tone="over">{said.text}</Notice> : <p className="text-[12.5px] text-muted-foreground">{said.text}</p>)}</div>
        </div>
      </div>
    </div>
  )
}

function Choose<T extends string>({ name, value, options, set, note }: { name: string; value: T; options: [T, string][]; set: (value: T) => void; note?: string }) {
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between gap-2"><span className="font-medium">{name}</span>{note && <span className="text-[12px] tabular-nums text-muted-foreground">{note}</span>}</div>
      <span role="group" aria-label={name} className="seg flex!">{options.map(([id, label]) => <button key={id} type="button" aria-pressed={value === id} className="flex-1 px-1! max-sm:h-9!" onClick={() => set(id)}>{label}</button>)}</span>
    </div>
  )
}

function Switch({ label, note, on, set }: { label: string; note: string; on: boolean; set: (on: boolean) => void }) {
  const id = useId()
  return (
    <div className="flex items-center gap-3">
      <span className="min-w-0 flex-1"><span id={id} className="block font-medium">{label}</span><span className="block text-[12.5px] text-muted-foreground">{note}</span></span>
      <button type="button" role="switch" aria-checked={on} aria-labelledby={id} className="toggle" onClick={() => set(!on)} />
    </div>
  )
}
