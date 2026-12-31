// A color someone chose, made readable where it is used (decision 0235). WCAG 2.2, 1.4.3:
// https://www.w3.org/TR/WCAG22/#contrast-minimum
type Color = [number, number, number]

const read = (hex: string): Color => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16)) as Color
const write = (color: Color) => `#${color.map((part) => Math.round(part).toString(16).padStart(2, '0')).join('')}`

const luminance = (color: Color) => {
  const [r, g, b] = color.map((part) => {
    const c = part / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }) as Color
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** From 1, the same, to 21, black on white. */
export function contrast(a: string, b: string): number {
  const [low, high] = [luminance(read(a)), luminance(read(b))].sort((x, y) => x - y) as [number, number]
  return (high + 0.05) / (low + 0.05)
}

/** What text needs to be read. A line in a chart needs less. */
const ENOUGH = 4.5
/** What a panel is drawn on, as in `inset.css`. */
export const PANELS = { light: '#ffffff', dark: '#141414' } as const

/** The color itself where it can be read, or the nearest darker or lighter one that can. */
export function readable(color: string, on: string): string {
  if (contrast(color, on) >= ENOUGH) return color.toLowerCase()
  const from = read(color)
  const to = luminance(read(on)) > 0.18 ? 0 : 255
  for (let part = 1; part <= 100; part++) {
    const next = write(from.map((c) => c + ((to - c) * part) / 100) as Color)
    if (contrast(next, on) >= ENOUGH) return next
  }
  return write([to, to, to])
}
