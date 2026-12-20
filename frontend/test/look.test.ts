// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { applyLook, readLook, resolveTheme } from '../src/lib/look'

let deviceDark = false
let onChange: (() => void) | null = null

beforeEach(() => {
  deviceDark = false
  onChange = null
  vi.stubGlobal('matchMedia', () => ({
    get matches() { return deviceDark },
    addEventListener: (_: string, fn: () => void) => { onChange = fn },
  }))
})
afterEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
})

const save = (theme: unknown) => localStorage.setItem('openoptimize.look', JSON.stringify({ theme }))

it.each(['system', 'dark', 'light'] as const)('reads a saved %s', (theme) => {
  save(theme)
  expect(readLook().theme).toBe(theme)
})

it('starts on System with nothing saved, or something unreadable', () => {
  expect(readLook().theme).toBe('system')
  save('purple')
  expect(readLook().theme).toBe('system')
  localStorage.setItem('openoptimize.look', '{nope')
  expect(readLook().theme).toBe('system')
})

it('keeps the writing page and terms settings apart from the theme', () => {
  localStorage.setItem('openoptimize.look', JSON.stringify({ theme: 'light', page: 'dark', terms: true }))
  expect(readLook()).toEqual({ theme: 'light', page: 'dark', terms: true })
})

it('resolves System from the device, and leaves Dark and Light alone', () => {
  expect(resolveTheme('system', true)).toBe('dark')
  expect(resolveTheme('system', false)).toBe('light')
  expect(resolveTheme('dark', false)).toBe('dark')
  expect(resolveTheme('light', true)).toBe('light')
})

it('puts the resolved theme on <html>', () => {
  deviceDark = true
  applyLook(readLook())
  expect(document.documentElement.dataset.theme).toBe('dark')
})

// The first-paint script is a separate file (the page's policy forbids inline scripts), so check it agrees.
it('is matched by the first-paint script for every saved value and device setting', () => {
  const script = readFileSync(join(process.cwd(), 'public/theme.js'), 'utf8')
  for (const saved of [undefined, 'system', 'dark', 'light', 'purple', 'broken', 'blocked']) {
    for (const dark of [true, false]) {
      deviceDark = dark
      vi.restoreAllMocks()
      if (saved === undefined) localStorage.clear()
      else if (saved === 'broken') localStorage.setItem('openoptimize.look', '{nope')
      else if (saved === 'blocked') vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked') })
      else save(saved)
      delete document.documentElement.dataset.theme
      new Function(script)()
      const early = document.documentElement.dataset.theme
      applyLook(readLook())
      vi.restoreAllMocks()
      expect(early, `${saved} on a ${dark ? 'dark' : 'light'} device`).toBe(document.documentElement.dataset.theme)
    }
  }
})
