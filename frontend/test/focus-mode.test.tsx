// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { brief as built } from '../../packages/scorer/test/fixture'
import { Workbench } from '../src/components/Workbench'
import { FOCUS_KEY, focusMessage, isFocusShortcut, useFocusing, useFocusMode } from '../src/lib/focus'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
async function mount(node: React.ReactNode) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => root?.render(node))
  return host
}
beforeEach(() => {
  vi.stubGlobal('Worker', class { onmessage = null; postMessage() {} terminate() {} })
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }))
})
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('the remembered setting', () => {
  let seen: [boolean, (on: boolean) => void] | null = null
  function Probe() {
    seen = useFocusMode()
    return null
  }

  it('is off until it is turned on, and is kept in this browser', async () => {
    await mount(<Probe />)
    expect(seen?.[0]).toBe(false)
    await act(async () => seen?.[1](true))
    expect(seen?.[0]).toBe(true)
    expect(localStorage.getItem(FOCUS_KEY)).toBe('open')
    // A new page in the same browser starts in focus mode.
    act(() => root?.unmount())
    await mount(<Probe />)
    expect(seen?.[0]).toBe(true)
    await act(async () => seen?.[1](false))
    expect(localStorage.getItem(FOCUS_KEY)).toBe('closed')
  })

  it('reads anything else saved as off', async () => {
    localStorage.setItem(FOCUS_KEY, 'maybe')
    await mount(<Probe />)
    expect(seen?.[0]).toBe(false)
  })
})

describe('the shortcut', () => {
  const press = (over: Partial<KeyboardEvent>) => ({ key: '|', code: 'Backslash', metaKey: false, ctrlKey: false, shiftKey: true, altKey: false, ...over })

  it('is ⌘ Shift \\ on a Mac and Ctrl Shift \\ elsewhere', () => {
    expect(isFocusShortcut(press({ metaKey: true }), true)).toBe(true)
    expect(isFocusShortcut(press({ ctrlKey: true }), false)).toBe(true)
    expect(isFocusShortcut(press({ ctrlKey: true }), true)).toBe(false)
    expect(isFocusShortcut(press({ metaKey: true }), false)).toBe(false)
  })

  it('needs Shift, so ⌘ \\ stays the menu’s, and takes no Alt', () => {
    expect(isFocusShortcut(press({ metaKey: true, shiftKey: false, key: '\\' }), true)).toBe(false)
    expect(isFocusShortcut(press({ metaKey: true, altKey: true }), true)).toBe(false)
  })

  it('reads the key by what it types or where it sits', () => {
    expect(isFocusShortcut(press({ ctrlKey: true, key: '\\', code: 'KeyX' }), false)).toBe(true)
    expect(isFocusShortcut(press({ ctrlKey: true, key: 'Dead', code: 'IntlBackslash' }), false)).toBe(true)
    // A UK keyboard's # and a German one's < sit there too, and are not this shortcut.
    expect(isFocusShortcut(press({ ctrlKey: true, key: '~', code: 'Backslash' }), false)).toBe(false)
    expect(isFocusShortcut(press({ ctrlKey: true, key: '>', code: 'IntlBackslash' }), false)).toBe(false)
    expect(isFocusShortcut(press({ ctrlKey: true, key: 'k', code: 'KeyK' }), false)).toBe(false)
  })
})

describe('the status message', () => {
  it('says how to leave when it turns on, and that it is off when it turns off', () => {
    expect(focusMessage(true)).toBe('Focus mode on. Press Escape to leave.')
    expect(focusMessage(false)).toBe('Focus mode off.')
  })

  it('is said once, in a status region of its own, and the frame steps back while it is on', async () => {
    let focusing = false
    function Frame() {
      focusing = useFocusing()
      return null
    }
    const draft = { doc: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Hello' }] }] }, seo_title: '', description: '', revision: 1, score: null, words: 1, scorer: 'test', updated: '2026-12-01T00:00:00Z' }
    // The frame is a screen apart from the editor, as the app bar is.
    const frameRoot = createRoot(document.body.appendChild(document.createElement('div')))
    await act(async () => frameRoot.render(<Frame />))
    const router = createMemoryRouter([{ path: '/', element: <><Workbench ai={{ weights: { coverage: 70, opening: 20, quotable: 10 }, pages: null }} brief={built} keyword="how to clean gutters" target={70} draft={draft} canEdit save={vi.fn()} /></> }], { initialEntries: ['/'] })
    const host = await mount(<RouterProvider router={router} />)
    const status = () => host.querySelector('[data-testid="focus-said"]')
    const save = () => host.querySelector('[role="status"]:not([data-testid])')
    // Nothing is said on opening the screen.
    expect(status()?.textContent).not.toContain('Focus mode')
    expect(focusing).toBe(false)

    await act(async () => (host.querySelector('button[aria-label="Focus mode"]') as HTMLButtonElement).click())
    expect(status()?.getAttribute('role')).toBe('status')
    expect(status()?.textContent).toBe(focusMessage(true))
    // The save state's region is read whole on every save, so the message is never in it.
    expect(save()?.textContent).not.toContain('Focus mode')
    expect(focusing).toBe(true)
    expect(localStorage.getItem(FOCUS_KEY)).toBe('open')

    const leave = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('Leave focus'))
    await act(async () => leave?.click())
    expect(status()?.textContent).toBe(focusMessage(false))
    expect(focusing).toBe(false)

    // The editor going away puts the frame back, whatever was remembered.
    await act(async () => (host.querySelector('button[aria-label="Focus mode"]') as HTMLButtonElement).click())
    expect(focusing).toBe(true)
    act(() => root?.unmount())
    root = undefined
    expect(focusing).toBe(false)
    act(() => frameRoot.unmount())
  })
})
