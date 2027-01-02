import { describe, expect, it } from 'vitest'
import { contrast, PANELS, readable } from '@/lib/contrast'

describe('a color someone chose', () => {
  it('is measured as WCAG does', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21)
    expect(contrast('#777777', '#ffffff')).toBeCloseTo(4.48, 2)
  })
  it('is left alone where it can be read', () => {
    expect(readable('#0A66C2', PANELS.light)).toBe('#0a66c2')
  })
  it('can always be read, on white and on dark', () => {
    for (const color of ['#ffff00', '#ffffff', '#000000', '#808080', '#ff0000', '#00ff00', '#0000ff', '#0a66c2', '#ff5aa9'])
      for (const on of Object.values(PANELS)) expect(contrast(readable(color, on), on), `${color} on ${on}`).toBeGreaterThanOrEqual(4.5)
  })
  it('keeps its hue when it is made darker', () => {
    const [r, g, b] = [1, 3, 5].map((n) => parseInt(readable('#ffcc00', PANELS.light).slice(n, n + 2), 16)) as [number, number, number]
    expect(r).toBeGreaterThan(g)
    expect(g).toBeGreaterThan(b)
  })
})
