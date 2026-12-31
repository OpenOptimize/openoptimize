// A chart as a picture to share (decision 0230). It is drawn here, on a canvas in the browser, from
// figures already on the screen, so nothing is sent anywhere. Any chart can use it by describing itself
// as a `Picture`; how pictures look is all in this file.
import { LOOP_SMALL } from '@/brand/loop'
import { dayName, daysName } from './sites'
import type { DayRange } from './types'

export type Tone = 'brand' | 'foreground' | 'good' | 'over'
export type PictureFigure = {
  name: string
  value: string
  tone: Tone
  /** `better` is null when a gain can't be told from a loss, as with uneven dates. */
  change: { by: string; up: boolean; better: boolean | null; was: string } | null
}
export type PictureLine = {
  name: string
  tone: Tone
  values: (number | null)[]
  before: (number | null)[]
  /** From the top of the plot to the bottom: position 1 is at the top, and nought clicks at the bottom. */
  top: number
  bottom: number
  tick: (n: number) => string
}
export type Picture = {
  title: string
  /** Said instead of `title` with the site hidden, when the title could name it: a page, or a query. */
  hidden?: string
  site: { name: string; home: string }
  /** What the figures were narrowed to, such as a country. */
  about: string[]
  /** Said instead of `about` with the site hidden, when that could name it: a filter by URL or query. */
  hiddenAbout?: string[]
  period: DayRange
  compared: DayRange | null
  figures: PictureFigure[]
  lines: PictureLine[]
  /** The first day of each point. */
  days: string[]
  /** How many points at the end may still change. */
  changing: number
  source: string
  /** What to know before reading anything into the lines, each a sentence. */
  notes: string[]
}

export const SHAPES = {
  slide: { name: 'Slide', width: 960, height: 540 },
  square: { name: 'Square', width: 800, height: 800 },
  tall: { name: 'Tall', width: 640, height: 800 },
  wide: { name: 'Wide', width: 1000, height: 420 },
} as const
export const STYLES = { framed: 'Framed', plain: 'Plain', bold: 'Bold' } as const
export type Look = {
  shape: keyof typeof SHAPES
  style: keyof typeof STYLES
  theme: 'light' | 'dark'
  /** Leaves out the site's name and icon, and any page or query in the title. */
  hide: boolean
  mark: boolean
}
export const LOOK: Look = { shape: 'slide', style: 'framed', theme: 'light', hide: false, mark: true }
/** Pixels for each unit, so text stays sharp on a slide or a phone. */
export const SCALE = 2

// The tokens in inset.css, which a canvas can't read for the theme that isn't showing. A test keeps them the same.
export const PALETTES = {
  light: { background: '#f4f4f4', panel: '#ffffff', foreground: '#111111', 'muted-foreground': '#6a6a6a', border: '#e6e6e6', brand: '#d6146f', good: '#0c7a3d', over: '#b84a00' },
  dark: { background: '#0a0a0a', panel: '#141414', foreground: '#f2f2f2', 'muted-foreground': '#929292', border: '#282828', brand: '#ff5aa9', good: '#8df0a8', over: '#ffab5c' },
} as const
export const PENS = { hl: '#ff3f9b', 'hl-ink': '#111111' } as const

const UI = "'Inter Variable', system-ui, sans-serif"
const DISPLAY = "'Bricolage Grotesque Variable', system-ui, sans-serif"
const DASH = [6, 5]
const DOTS = [0.1, 6]

/** What was kept from last time, leaving out anything this version doesn't know. */
export function readLook(saved: string | null): Look {
  try {
    const was = JSON.parse(saved ?? '{}') as Partial<Look>
    return {
      shape: was.shape && Object.hasOwn(SHAPES, was.shape) ? was.shape : LOOK.shape,
      style: was.style && Object.hasOwn(STYLES, was.style) ? was.style : LOOK.style,
      theme: was.theme === 'dark' ? 'dark' : 'light',
      hide: was.hide === true,
      mark: was.mark !== false,
    }
  } catch {
    return LOOK
  }
}

export const aboutFor = (picture: Picture, hide: boolean) => (hide && picture.hiddenAbout) || picture.about
export const titleFor = (picture: Picture, hide: boolean) => (hide && picture.hidden) || picture.title

/** A file name that says what it is, and names the site only when the picture does. */
export function fileName(title: string, picture: Picture, look: Look): string {
  const name = [...(look.hide ? [] : [picture.site.name]), title].join(' ').normalize('NFKD').replace(/\p{M}/gu, '').replace(/[^\p{L}\p{N}]+/gu, '-')
  // Shortened before the dates, which tell two pictures of one chart apart.
  return `${[name.slice(0, 95).replace(/^-+|-+$/g, '').toLowerCase() || 'chart', picture.period.start, 'to', picture.period.end].join('-')}.png`
}

/** The picture in words, for someone who can't see it. */
export function spoken(title: string, picture: Picture, look: Look): string {
  const figures = picture.figures.map((f) => `${f.name} ${f.value}${f.change ? `, was ${f.change.was}` : ''}`)
  const { period, compared } = picture
  const days = `${daysName(period.start, period.end)}${compared ? `, compared with ${daysName(compared.start, compared.end)}` : ''}`
  const last = [...(picture.changing ? ['The newest days may still change'] : []), picture.source, ...picture.notes].map((said) => said.replace(/\.$/, ''))
  return `${[...(look.hide ? [] : [picture.site.name]), title, ...aboutFor(picture, look.hide), days, ...figures, ...last].join('. ')}.`
}

/** Shortened to fit, with an ellipsis. */
function fit(ctx: CanvasRenderingContext2D, text: string, width: number): string {
  if (ctx.measureText(text).width <= width) return text
  const letters = [...text]
  let [low, high] = [0, letters.length]
  while (low < high) {
    const middle = Math.ceil((low + high) / 2)
    if (ctx.measureText(`${letters.slice(0, middle).join('').trimEnd()}…`).width <= width) low = middle
    else high = middle - 1
  }
  return `${letters.slice(0, low).join('').trimEnd()}…`
}

/** The most letters of `text` that fit, and what is left. At least one, or it would never end. */
function cut(ctx: CanvasRenderingContext2D, text: string, width: number): [string, string] {
  const letters = [...text]
  let n = 1
  while (n < letters.length && ctx.measureText(letters.slice(0, n + 1).join('')).width <= width) n++
  return [letters.slice(0, n).join(''), letters.slice(n).join('')]
}

/** In lines. A word too long for one, or a language without spaces, breaks between letters. Only the last is cut short. */
export function wrap(ctx: CanvasRenderingContext2D, text: string, width: number, most: number): string[] {
  const wide = (line: string) => ctx.measureText(line).width > width
  const words = text.trim().split(/\s+/)
  const lines: string[] = []
  while (words.length && lines.length < most - 1) {
    let line = words.shift()!
    if (wide(line)) {
      const [here, rest] = cut(ctx, line, width)
      line = here
      words.unshift(rest)
    } else while (words.length && !wide(`${line} ${words[0]}`)) line += ` ${words.shift()}`
    lines.push(line)
  }
  if (words.length) lines.push(fit(ctx, words.join(' '), width))
  return lines
}

export type Placed = { columns: number; across: number; size: number; row: number; was: boolean }
const NAMED = 16
const LEAST = 20
/** How far under a figure its change is set, clear of the tails of its commas. */
const below = (size: number) => 12 + size * 0.2
const rowOf = (size: number) => Math.ceil(NAMED + size * 0.86 + below(size) + 9)
const CHANGE = '600 13px'

/** How to set several figures so that none is ever cut short: a number with letters missing is another number.
 * Smaller first, then in fewer columns, and only then without what it was before. */
export function place(ctx: CanvasRenderingContext2D, figures: PictureFigure[], width: number, height: number, size: number, cap: number): Placed {
  const widest = (font: string, of: (f: PictureFigure) => string) => {
    ctx.font = `${font} ${font.startsWith('700') ? DISPLAY : UI}`
    return Math.max(0, ...figures.map((f) => ctx.measureText(of(f)).width))
  }
  const named = NAMED + widest('500 13px', (f) => f.name)
  // Too little height is the lesser trouble: the plot gives way.
  for (const room of [height, Infinity]) {
    for (const was of [true, false]) {
      const moved = widest(CHANGE, (f) => (f.change ? changeText(f.change, was) : ''))
      for (const columns of [figures.length, 2, 1].filter((n, i) => !i || n < figures.length)) {
        const across = Math.min(width / columns, cap)
        for (let now = size; now >= LEAST; now -= 2) {
          const row = rowOf(now)
          if (row * Math.ceil(figures.length / columns) <= room && Math.max(named, moved, widest(`700 ${now}px`, (f) => f.value)) <= across - 10) return { columns, across, size: now, row, was }
        }
      }
    }
  }
  return { columns: 1, across: width, size: LEAST, row: rowOf(LEAST), was: false }
}

const changeText = ({ better, up, by, was }: NonNullable<PictureFigure['change']>, whole: boolean) =>
  [better === null ? '' : `${up ? '↑' : '↓'} ${by}`, whole || better === null ? `was ${was}` : ''].filter(Boolean).join('  ')

type Box = { x: number; y: number; width: number; height: number }

/** Draws the whole picture, at the size its shape asks for. `icon` is the site's, or null for its first letter. */
export function draw(canvas: HTMLCanvasElement, picture: Picture, title: string, look: Look, icon: HTMLImageElement | null): void {
  const { width, height } = SHAPES[look.shape]
  const colors = PALETTES[look.theme]
  const muted = colors['muted-foreground']
  canvas.width = width * SCALE
  canvas.height = height * SCALE
  const ctx = canvas.getContext('2d')!
  ctx.scale(SCALE, SCALE)
  ctx.textBaseline = 'alphabetic'
  const say = (text: string, x: number, y: number, font: string, color: string, align: CanvasTextAlign = 'left') => {
    ctx.font = font
    ctx.fillStyle = color
    ctx.textAlign = align
    ctx.fillText(text, x, y)
    return ctx.measureText(text).width
  }
  const rounded = (x: number, y: number, w: number, h: number, r: number | number[], color: string) => {
    ctx.beginPath()
    ctx.roundRect(x, y, w, h, r)
    ctx.fillStyle = color
    ctx.fill()
  }

  const wide = look.shape === 'wide'
  const frame = look.style === 'plain' ? 0 : wide ? 20 : 26
  ctx.fillStyle = look.style === 'plain' ? colors.panel : look.style === 'bold' ? PENS.hl : colors.background
  ctx.fillRect(0, 0, width, height)
  if (frame) {
    rounded(frame, frame, width - frame * 2, height - frame * 2, 18, colors.panel)
    if (look.style === 'framed') {
      ctx.strokeStyle = colors.border
      ctx.lineWidth = 1
      ctx.stroke()
    }
  }
  const edge = frame + (frame ? 30 : 40)
  const all: Box = { x: edge, y: edge, width: width - edge * 2, height: height - edge * 2 }

  // --- the foot: where the figures are from, and the mark
  const foot = all.y + all.height
  const mark = look.mark ? drawMark(ctx, all.x + all.width, foot, colors.foreground, muted) : 0
  const wideSide = Math.round(all.width * 0.36)
  // Under the plot when that has a side to itself, so the figures have the whole height.
  const footAt = wide ? all.x + wideSide + 36 : all.x
  const footFont = `400 12.5px ${UI}`
  ctx.font = footFont
  const said = wrap(ctx, [picture.source, ...picture.notes].join('. ').replace(/\.\./g, '.'), all.x + all.width - footAt - mark - 24, 3)
  said.forEach((line, n) => say(line, footAt, foot - 17 * (said.length - 1 - n), footFont, muted))
  const bottom = foot - 34 - 17 * (said.length - 1)

  // --- the head: the site, the title, and the dates, which are also the key to the lines
  const side = wide ? { ...all, width: wideSide } : all
  let y = side.y
  if (!look.hide) {
    drawIcon(ctx, picture.site.name, icon, side.x, y, 26, colors)
    ctx.font = `600 15px ${UI}`
    say(fit(ctx, picture.site.name, side.width - 36), side.x + 36, y + 18.5, `600 15px ${UI}`, colors.foreground)
    y += 26 + 12
  }
  const size = wide ? 25 : 32
  ctx.font = `700 ${size}px ${DISPLAY}`
  for (const line of wrap(ctx, title, side.width, 2)) {
    y += size
    say(line, side.x, y, `700 ${size}px ${DISPLAY}`, colors.foreground)
    y += size * 0.16
  }
  const small = `400 14px ${UI}`
  const about = aboutFor(picture, look.hide)
  if (about.length) {
    y += 21
    ctx.font = small
    say(fit(ctx, about.join(', '), side.width), side.x, y, small, muted)
  }
  const one = picture.lines.length === 1
  const old = one ? muted : colors.foreground
  const keys: { text: string; color?: string; dash?: number[]; dim?: boolean }[] = [
    { text: daysName(picture.period.start, picture.period.end), color: picture.compared || picture.changing ? (one ? colors[picture.lines[0]!.tone] : colors.foreground) : undefined },
    ...(picture.compared ? [{ text: daysName(picture.compared.start, picture.compared.end), color: old, dash: one ? [] : DASH, dim: !one }] : []),
    ...(picture.changing ? [{ text: 'May still change', color: one ? colors[picture.lines[0]!.tone] : colors.foreground, dash: DOTS }] : []),
  ]
  y += 23
  let at = side.x
  for (const key of keys) {
    ctx.font = small
    const wanted = (key.color ? 26 : 0) + ctx.measureText(key.text).width
    if (at > side.x && at + wanted > side.x + side.width) {
      at = side.x
      y += 20
    }
    if (key.color) {
      stroke(ctx, [[at, y - 4.5], [at + 18, y - 4.5]], key.color, 2, key.dash ?? [], key.dim ? 0.65 : 1)
      at += 26
    }
    at += say(key.text, at, y, small, muted) + 22
  }

  // --- the figures
  y += wide ? 20 : 26
  const { figures } = picture
  const alone = figures.length === 1
  const big = alone ? (look.style === 'bold' ? 68 : 52) : wide ? 28 : look.style === 'bold' ? 40 : 34
  // The plot keeps at least this much.
  const most = (wide ? foot + 5 : bottom - 124) - y
  let set = place(ctx, figures, side.width, most, big, wide || alone ? side.width : 240)
  // Beside one large figure there is room for its change on the same line.
  const only = figures[0]?.change
  let beside = false
  if (alone && only) {
    ctx.font = `700 ${big}px ${DISPLAY}`
    const own = ctx.measureText(figures[0]!.value).width + 14
    ctx.font = `600 17px ${UI}`
    beside = own + ctx.measureText(changeText(only, true)).width <= side.width
    if (beside) set = { columns: 1, across: side.width, size: big, row: NAMED + big + 10, was: true }
  }
  figures.forEach((figure, n) => {
    const x = side.x + set.across * (n % set.columns)
    const down = y + set.row * Math.floor(n / set.columns)
    rounded(x, down + 3, 10, 10, 3, colors[figure.tone])
    say(figure.name, x + 16, down + 12, `500 13px ${UI}`, muted)
    const line = down + NAMED + set.size * 0.86
    const width = say(figure.value, x, line, `700 ${set.size}px ${DISPLAY}`, colors.foreground)
    if (!figure.change) return
    const { by, up, better, was } = figure.change
    const [left, base, large] = beside ? [x + width + 14, line - 3, 17] : [x, line + below(set.size), 13]
    const moved = better === null ? 0 : say(`${up ? '↑' : '↓'} ${by}`, left, base, `600 ${large}px ${UI}`, better ? colors.good : colors.over) + 8
    if (set.was || better === null) say(`was ${was}`, left + moved, base, `400 ${large}px ${UI}`, muted)
  })
  const under = y + set.row * Math.ceil(figures.length / set.columns)

  drawPlot(ctx, picture, wide
    ? { x: side.x + side.width + 36, y: all.y, width: all.width - side.width - 36, height: bottom - all.y }
    : { x: all.x, y: under + 14, width: all.width, height: bottom - under - 14 }, look, colors)
}

function stroke(ctx: CanvasRenderingContext2D, points: [number, number][], color: string, width: number, dash: number[] = [], alpha = 1) {
  ctx.save()
  ctx.globalAlpha = alpha
  ctx.strokeStyle = color
  ctx.lineWidth = width
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  ctx.setLineDash(dash)
  ctx.beginPath()
  points.forEach(([x, y], n) => (n ? ctx.lineTo(x, y) : ctx.moveTo(x, y)))
  ctx.stroke()
  ctx.restore()
}

/** Unbroken stretches of a line, as places in it. */
function runs(values: (number | null)[]): number[][] {
  const found: number[][] = []
  values.forEach((value, n) => {
    if (value === null) return
    const last = found.at(-1)
    if (last && last.at(-1) === n - 1) last.push(n)
    else found.push([n])
  })
  return found
}

/** Each line keeps to its own scale, as on the screen: one or two are labeled at the sides, and more are not. */
function drawPlot(ctx: CanvasRenderingContext2D, picture: Picture, box: Box, look: Look, colors: (typeof PALETTES)[Look['theme']]) {
  const { lines, days, changing } = picture
  const font = `400 12px ${UI}`
  const muted = colors['muted-foreground']
  ctx.font = font
  const sides = lines.length < 3 ? lines : []
  const ticks = (l: PictureLine) => [l.top, (l.top + l.bottom) / 2, l.bottom].map(l.tick)
  const room = (l: PictureLine | undefined) => (l ? Math.max(...ticks(l).map((t) => ctx.measureText(t).width)) + 12 : 2)
  const [left, right] = [room(sides[0]), room(sides[1])]
  // Two scales need their names above them.
  const top = box.y + (sides.length > 1 ? 24 : 8)
  const bottom = box.y + box.height - 22
  const x0 = box.x + left
  const across = box.width - left - right
  const end = days.length - 1
  const x = (n: number) => x0 + (end > 0 ? (across * n) / end : 0)
  const y = (l: PictureLine, v: number) => top + ((v - l.top) / (l.bottom - l.top)) * (bottom - top)
  const label = (text: string, at: number, down: number, align: CanvasTextAlign, color: string = muted) => {
    ctx.font = font
    ctx.fillStyle = color
    ctx.textAlign = align
    ctx.fillText(text, at, down)
  }

  for (const part of [0, 0.5, 1]) stroke(ctx, [[x0, top + (bottom - top) * part], [x0 + across, top + (bottom - top) * part]], colors.border, 1)
  sides.forEach((l, n) => {
    const edge = n ? box.x + box.width : x0 - 10
    if (sides.length > 1) label(l.name, n ? box.x + box.width : box.x, box.y + 8, n ? 'right' : 'left', colors[l.tone])
    ticks(l).forEach((t, i) => label(t, edge, top + ((bottom - top) * i) / 2 + 4, 'right'))
  })
  const most = Math.max(2, Math.floor(across / 96))
  const every = Math.max(1, Math.ceil(days.length / most))
  days.forEach((day, n) => {
    if (n % every || (n && x0 + across - x(n) < 24)) return
    label(dayName(day), x(n), bottom + 20, n ? 'center' : 'left')
  })

  const one = lines.length === 1
  for (const l of [...lines].reverse()) {
    const color = colors[l.tone]
    const place = (values: (number | null)[]) => (n: number): [number, number] => [x(n), y(l, values[n]!)]
    const put = (values: (number | null)[], shade: string, width: number, dash: number[], alpha: number) => {
      for (const run of runs(values)) {
        const points = run.map(place(values))
        if (points.length > 1) stroke(ctx, points, shade, width, dash, alpha)
        else dot(ctx, points[0]!, shade, 2.5, alpha)
      }
    }
    put(l.before, one ? muted : color, 1.75, one ? [] : DASH, one ? 1 : 0.65)
    const settled = l.values.map((v, n) => (n >= l.values.length - changing ? null : v))
    if (look.style === 'bold' && l === lines[0]) {
      for (const run of runs(settled)) {
        const points = run.map(place(settled))
        ctx.save()
        ctx.globalAlpha = 0.12
        ctx.fillStyle = color
        ctx.beginPath()
        ctx.moveTo(points[0]![0], bottom)
        for (const [px, py] of points) ctx.lineTo(px, py)
        ctx.lineTo(points.at(-1)![0], bottom)
        ctx.fill()
        ctx.restore()
      }
    }
    put(settled, color, 2.75, [], 1)
    for (let n = Math.max(1, l.values.length - changing); n < l.values.length; n++) {
      if (l.values[n] != null && l.values[n - 1] != null) stroke(ctx, [place(l.values)(n - 1), place(l.values)(n)], color, 2.75, DOTS)
    }
  }
}

function dot(ctx: CanvasRenderingContext2D, [x, y]: [number, number], color: string, r: number, alpha = 1) {
  ctx.save()
  ctx.globalAlpha = alpha
  ctx.fillStyle = color
  ctx.beginPath()
  ctx.arc(x, y, r, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
}

/** The site's icon on white, or the first letter of its name, as in the menu. */
function drawIcon(ctx: CanvasRenderingContext2D, name: string, icon: HTMLImageElement | null, x: number, y: number, size: number, colors: (typeof PALETTES)[Look['theme']]) {
  ctx.beginPath()
  ctx.roundRect(x, y, size, size, 6)
  ctx.fillStyle = icon ? '#ffffff' : colors.foreground
  ctx.fill()
  if (icon) {
    ctx.strokeStyle = colors.border
    ctx.lineWidth = 1
    ctx.stroke()
    // Not every icon is square.
    const room = size - 8
    const [wide, high] = [icon.naturalWidth || room, icon.naturalHeight || room]
    const by = Math.min(room / wide, room / high)
    ctx.drawImage(icon, x + (size - wide * by) / 2, y + (size - high * by) / 2, wide * by, high * by)
    return
  }
  ctx.font = `600 ${size * 0.58}px ${UI}`
  ctx.fillStyle = colors.panel
  ctx.textAlign = 'center'
  ctx.fillText([...name.trim()][0]?.toUpperCase() ?? '', x + size / 2, y + size * 0.71)
}

/** "Made with" and the logo as the menu draws it, ending at `right`. Returns how wide it came out. */
function drawMark(ctx: CanvasRenderingContext2D, right: number, base: number, ink: string, muted: string): number {
  const size = 16
  const font = `700 ${size}px ${DISPLAY}`
  ctx.textAlign = 'left'
  ctx.font = font
  const spacing = 'letterSpacing' in ctx
  if (spacing) ctx.letterSpacing = '-0.4px'
  const [pen, rest] = [ctx.measureText('pen').width, ctx.measureText('Optimize').width]
  const loop = size * 0.94
  const label = loop + pen + size * 0.13
  const start = right - rest - label
  ctx.save()
  ctx.translate(start + label / 2, base - size * 0.32)
  ctx.rotate((-1.6 * Math.PI) / 180)
  ctx.translate(-label / 2, size * 0.32)
  ctx.beginPath()
  ctx.roundRect(0, -size * 0.87, label, size * 1.12, [2.2, 4.8, 3.2, 4.2])
  ctx.fillStyle = PENS.hl
  ctx.fill()
  ctx.fillStyle = PENS['hl-ink']
  ctx.fillText('pen', loop - size * 0.01, 0)
  ctx.translate(size * 0.09, -size * 0.79)
  ctx.scale(loop / 32, loop / 32)
  ctx.fill(new Path2D(LOOP_SMALL))
  ctx.restore()
  ctx.fillStyle = ink
  ctx.fillText('Optimize', right - rest, base)
  if (spacing) ctx.letterSpacing = '0px'
  ctx.font = `400 12.5px ${UI}`
  ctx.fillStyle = muted
  ctx.textAlign = 'right'
  ctx.fillText('Made with', start - 6, base)
  return right - start + 6 + ctx.measureText('Made with').width
}

/** Everything `draw` needs that has to be waited for: the fonts for these letters, and the icon. */
export async function prepare(text: string, src: string | undefined): Promise<HTMLImageElement | null> {
  const fonts = [`700 32px ${DISPLAY}`, `400 14px ${UI}`, `600 14px ${UI}`]
  // A font that won't load leaves the system's own, which still makes a picture.
  await Promise.all(fonts.map((font) => document.fonts.load(font, `${text} OpenOptimize 0123456789`).catch(() => [])))
  if (!src) return null
  const image = new Image()
  image.src = src
  try {
    await image.decode()
    return image
  } catch {
    return null
  }
}

/** Made in one go. Chrome can start `canvas.toBlob` and never say it has finished, which leaves a copy waiting for good. */
export function toPng(canvas: HTMLCanvasElement): Blob {
  const data = canvas.toDataURL('image/png').split(',')[1]
  if (!data) throw new Error('The picture couldn’t be made.')
  return new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], { type: 'image/png' })
}
