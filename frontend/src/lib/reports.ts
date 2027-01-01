// What every report has in common: how its figures are drawn, and how its settings go in an address.
import { count, dayName } from './sites'
import type { ReportKind, ReportSetting, SavedReport, SettingValue } from './types'

type Settings = Record<string, SettingValue>

/** A figure as it is drawn. Nothing known is a dash, never 0. */
export function figure(value: number | string | null | undefined, kind: ReportKind): string {
  if (value === null || value === undefined) return '–'
  if (typeof value === 'string') return kind === 'date' ? dayName(value, true) : value
  if (kind === 'percent') return `${(value * 100).toFixed(1)}%`
  if (kind === 'position') return value.toFixed(1)
  if (kind === 'average') return value > 0 && value < 0.05 ? '<0.1' : value > 0 && value < 9.95 ? value.toFixed(1) : count(Math.round(value))
  if (kind === 'change') return value > 0 ? `+${count(value)}` : value < 0 ? `−${count(-value)}` : '0'
  return count(value)
}

/** One ink over the panel, from nothing to the most. It falls off faster than the figure, as most of a row is close to
    its best, and text stays readable on all of it. */
export const shadeOf = (part: number) => `color-mix(in oklab, var(--foreground) ${Math.round(part ** 2 * 26)}%, transparent)`

/** Which way a column is first sorted: names and positions from the first, and figures and dates from the most and the newest. */
export const firstWay = (kind: ReportKind | undefined) => (kind === undefined || kind === 'position' || kind === 'text' ? 'asc' : 'desc')

/** Only what differs from the usual, so an address stays short and follows the site's own limits. */
export function changed(settings: Settings, offered: ReportSetting[]): string {
  const own = offered.filter((s) => settings[s.name] !== undefined && settings[s.name] !== s.default)
  return own.length ? JSON.stringify(Object.fromEntries(own.map((s) => [s.name, settings[s.name]]))) : ''
}

/** What the address asks for, which is ahead of the answer while it loads and stays when it is refused. */
export function inAddress(said: string, offered: ReportSetting[]): Settings {
  let own: unknown
  try {
    own = JSON.parse(said || '{}')
  } catch { /* The server says what is wrong with it. */ }
  const given = (typeof own === 'object' && own ? own : {}) as Settings
  return Object.fromEntries(offered.map((s) => [s.name, given[s.name] ?? s.default]))
}

/** A saved report, opened with all it was saved with. */
export function savedTo(site: string, saved: SavedReport): string {
  const asked = new URLSearchParams({ saved: saved.id, settings: JSON.stringify(saved.settings), ...(saved.range !== '28' && { range: saved.range }) })
  return `/sites/${site}/reports/${saved.report}?${asked}`
}

/** The unbroken stretches of one value, as the first and last place of each. */
export function stretchesOf(all: (number | null)[], value: number): [number, number][] {
  const found: [number, number][] = []
  all.forEach((v, n) => {
    if (v !== value) return
    const last = found.at(-1)
    if (last?.[1] === n - 1) last[1] = n
    else found.push([n, n])
  })
  return found
}

/** Runs what it is given so many at a time, in order, as each card's figures are work for the database. */
export function queue(most: number) {
  let running = 0
  const waiting: (() => void)[] = []
  return async <T>(work: () => Promise<T>): Promise<T> => {
    if (running >= most) await new Promise<void>((go) => waiting.push(go))
    else running++
    try {
      return await work()
    } finally {
      // The next one takes this one's place, so the count stays as it is.
      const next = waiting.shift()
      if (next) next()
      else running--
    }
  }
}
