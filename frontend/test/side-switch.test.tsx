// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { brief as built } from '../../packages/scorer/test/fixture'
import { Workbench } from '../src/components/Workbench'
import type { DraftState } from '../src/lib/types'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal('Worker', class { onmessage = null; postMessage() {} terminate() {} })
})
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

const draft = (extra: Partial<DraftState> = {}): DraftState => ({ doc: { type: 'doc', content: [{ type: 'paragraph' }] }, seo_title: '', description: '', revision: 1, score: null, words: 0, scorer: 'test', updated: '2026-12-01T00:00:00Z', ...extra })
const saved = (props: { excerpt?: string; mode?: 'first' | 'none' | 'chosen' }) => ({ excerpt: props.excerpt ?? '', featured: { mode: props.mode ?? 'first', image: null, alt: '', resolved: null }, social: { title: '', description: '', image: { mode: 'featured' as const, image: null, resolved: null } } })

async function open(canEdit: boolean, state: DraftState, narrow = false) {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: narrow && query === '(width < 64rem)', media: query, addEventListener() {}, removeEventListener() {} }))
  const router = createMemoryRouter([{ path: '/', element: <Workbench ai={{ weights: { coverage: 70, opening: 20, quotable: 10 }, pages: null }} brief={built} keyword="how to clean gutters" target={70} draft={state} canEdit={canEdit} save={vi.fn()} /> }], { initialEntries: ['/'] })
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => root?.render(<RouterProvider router={router} />))
  return host
}
const switcher = (host: HTMLElement) => host.querySelector('[role=group][aria-label="Show in the side panel"]')
const press = (host: HTMLElement, name: string) => act(() => { [...host.querySelectorAll<HTMLButtonElement>('[role=group] button')].find((b) => b.textContent === name)!.click() })

describe('the Brief | Publishing switch', () => {
  it('is there for a writer, starting on Brief', async () => {
    const host = await open(true, draft())
    expect(switcher(host)).not.toBeNull()
    expect(host.querySelector('aside')!.getAttribute('aria-label')).toBe('Brief')
    expect([...switcher(host)!.querySelectorAll('button')].map((b) => [b.textContent, b.getAttribute('aria-pressed')])).toEqual([['Brief', 'true'], ['Publishing', 'false']])
  })

  it('shows the pane, and remembers the choice for the next visit', async () => {
    const host = await open(true, draft())
    press(host, 'Publishing')
    expect(host.querySelector('aside')!.getAttribute('aria-label')).toBe('Publishing')
    expect(host.querySelector('[data-testid=properties-pane]')).not.toBeNull()
    expect(host.textContent).not.toContain('Scoring…')
    act(() => root?.unmount())
    document.body.innerHTML = ''
    const again = await open(true, draft())
    expect(again.querySelector('aside')!.getAttribute('aria-label')).toBe('Publishing')
    press(again, 'Brief')
    expect(again.querySelector('[data-testid=properties-pane]')).toBeNull()
    expect(again.querySelector('aside')!.getAttribute('aria-label')).toBe('Brief')
    expect(again.textContent).toContain('Scoring…')
  })

  it('is left out for a reader when nothing is set, as with an empty writer’s brief', async () => {
    const host = await open(false, draft())
    expect(switcher(host)).toBeNull()
    expect(host.querySelector('aside')!.getAttribute('aria-label')).toBe('Brief')
  })

  it('stays on Brief for a reader with nothing set, even after Publishing was chosen', async () => {
    localStorage.setItem('openoptimize.side-panel', 'open')
    const host = await open(false, draft())
    expect(switcher(host)).toBeNull()
    expect(host.querySelector('[data-testid=properties-pane]')).toBeNull()
    expect(host.querySelector('aside')!.getAttribute('aria-label')).toBe('Brief')
  })

  it('is there for a reader once an excerpt, a featured image choice, an alt text or a slug is set, and the pane is read only', async () => {
    for (const state of [
      draft({ properties: saved({ excerpt: 'Set.' }) }),
      draft({ properties: saved({ mode: 'none' }) }),
      draft({ slug: 'a-slug' }),
    ]) {
      const host = await open(false, state)
      expect(switcher(host)).not.toBeNull()
      press(host, 'Publishing')
      for (const el of host.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('[data-testid=properties-pane] input, [data-testid=properties-pane] textarea')) expect(el.disabled).toBe(true)
      act(() => root?.unmount())
      document.body.innerHTML = ''
      localStorage.clear()
    }
  })

  it('opens the brief from the score chip even when Publishing was chosen', async () => {
    localStorage.setItem('openoptimize.side-panel', 'open')
    const host = await open(true, draft(), true)
    expect(host.querySelector('aside')).toBeNull()
    act(() => host.querySelector<HTMLButtonElement>('button[aria-label$="Open the brief."]')!.click())
    expect(host.querySelector('aside')!.getAttribute('aria-label')).toBe('Brief')
    // The remembered choice is not changed by it.
    expect(localStorage.getItem('openoptimize.side-panel')).toBe('open')
  })
})
