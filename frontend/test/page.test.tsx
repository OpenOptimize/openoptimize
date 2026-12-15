// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Notice } from '../src/components/Head'
import { useNarrow, useTitle } from '../src/lib/page'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
function mount(node: React.ReactNode) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root?.render(node))
  return host
}
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('Notice', () => {
  it('interrupts for a problem and waits its turn otherwise', () => {
    expect(renderToStaticMarkup(<Notice tone="over">Could not save</Notice>)).toContain('role="alert"')
    expect(renderToStaticMarkup(<Notice>No key set</Notice>)).toContain('role="status"')
  })
})

describe('useTitle', () => {
  function Screen({ title }: { title?: string }) {
    useTitle(title)
    return null
  }
  it('names the tab after the screen and puts the plain name back on leaving', () => {
    mount(<Screen title="People" />)
    expect(document.title).toBe('People · OpenOptimize')
    act(() => root?.render(<Screen title="Account" />))
    expect(document.title).toBe('Account · OpenOptimize')
    act(() => root?.unmount())
    root = undefined
    expect(document.title).toBe('OpenOptimize')
  })
})

describe('useNarrow', () => {
  function Probe() {
    return <span>{useNarrow(1024) ? 'drawer' : 'beside'}</span>
  }
  function media(matches: boolean) {
    const listeners = new Set<() => void>()
    const list = { matches, addEventListener: (_: string, f: () => void) => listeners.add(f), removeEventListener: (_: string, f: () => void) => listeners.delete(f) }
    vi.stubGlobal('matchMedia', (query: string) => {
      expect(query).toBe('(max-width: 1023px)')
      return list
    })
    return { set: (next: boolean) => { list.matches = next; listeners.forEach((f) => f()) }, listeners }
  }
  it('follows the window across the width', () => {
    const m = media(false)
    const host = mount(<Probe />)
    expect(host.textContent).toBe('beside')
    act(() => m.set(true))
    expect(host.textContent).toBe('drawer')
    act(() => root?.unmount())
    root = undefined
    expect(m.listeners.size).toBe(0)
  })
})
