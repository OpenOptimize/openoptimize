// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { createMemoryRouter, MemoryRouter, Route, RouterProvider, Routes } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../src/lib/api'
import type { WorkspaceSettings } from '../src/lib/types'
import { Settings } from '../src/screens/Settings'

// The Sites section has its own browser tests (e2e/sites.pw.ts); these cover the score split.
vi.mock('../src/components/Sites', () => ({ Sites: () => null }))

const sections = ['Workspace', 'Scoring', 'Sites', 'Branding', 'People', 'Integrations', 'API and webhooks', 'Usage and budget']

const ownerDefault: WorkspaceSettings = {
  can_manage: true,
  score_split: { coverage: 65, usage: 10, structure: 25 },
  default_score_split: { coverage: 65, usage: 10, structure: 25 },
  ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
  default_ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
}

async function render(data: WorkspaceSettings, at = '/settings/scoring') {
  vi.spyOn(api, 'get').mockResolvedValue(data)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route path="/settings/:section?" element={<Settings />} />
        <Route path="*" element={<p>Moved away</p>} />
      </Routes>
    </MemoryRouter>,
  ))
  return { host, done: () => { act(() => root.unmount()); host.remove() } }
}

function setNumber(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('lets an owner pick a preset, save a split and reset to defaults', async () => {
  const put = vi.spyOn(api, 'put').mockResolvedValue({
    ...ownerDefault,
    score_split: { coverage: 85, usage: 15, structure: 0 },
  })
  const { host, done } = await render(ownerDefault)
  try {
    const text = host.textContent ?? ''
    expect(text).toContain('Default')
    expect(text).toContain('No structure')
    expect(text).toContain('Coverage only')
    expect(text).toContain('No usage penalty')
    expect(text).toContain('Adds up to 100')

    const preset = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('No structure'))!
    await act(async () => { preset.click() })
    expect(preset.getAttribute('aria-pressed')).toBe('true')

    const save = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Save changes')!
    expect(save.disabled).toBe(false)
    await act(async () => { save.click() })
    expect(put).toHaveBeenCalledWith('/settings', { score_split: { coverage: 85, usage: 15, structure: 0 } })
    expect(host.textContent).toContain('Score split saved.')

    const reset = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Reset to defaults')!
    await act(async () => { reset.click() })
    const cov = host.querySelector<HTMLInputElement>('input[aria-label="Coverage weight"]')!
    const use = host.querySelector<HTMLInputElement>('input[aria-label="Usage weight"]')!
    const str = host.querySelector<HTMLInputElement>('input[aria-label="Structure weight"]')!
    expect([cov.value, use.value, str.value]).toEqual(['65', '10', '25'])
  } finally {
    done()
  }
})

it('blocks saving when the three parts do not add up to 100', async () => {
  const put = vi.spyOn(api, 'put')
  const { host, done } = await render(ownerDefault)
  try {
    const cov = host.querySelector<HTMLInputElement>('input[aria-label="Coverage weight"]')!
    await act(async () => { setNumber(cov, '50') })
    expect(host.textContent).toContain('Adds up to 85, needs 100')
    const save = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Save changes')!
    expect(save.disabled).toBe(true)
    expect(put).not.toHaveBeenCalled()
  } finally {
    done()
  }
})

it('shows the split without controls if the server says it cannot be changed', async () => {
  const { host, done } = await render({
    can_manage: false,
    score_split: { coverage: 85, usage: 15, structure: 0 },
    default_score_split: { coverage: 65, usage: 10, structure: 25 },
    ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
    default_ai_score_split: { coverage: 70, opening: 20, quotable: 10 },
  })
  try {
    const text = host.textContent ?? ''
    expect(text).toContain('85%')
    expect(text).toContain('15%')
    expect(text).toContain('0%')
    expect(text).toContain('Only an owner or admin can change the workspace score split.')
    expect(host.querySelector('input[type="number"]')).toBeNull()
    expect([...host.querySelectorAll('button')].find((b) => b.textContent === 'Save changes')).toBeUndefined()
  } finally {
    done()
  }
})

it('lists every section beside the open one, each at its own address', async () => {
  const { host, done } = await render(ownerDefault)
  try {
    const nav = host.querySelector('nav[aria-label="Settings"]')!
    expect([...nav.querySelectorAll('a')].map((a) => a.textContent)).toEqual(sections)
    expect([...nav.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(['/settings/workspace', '/settings/scoring', '/settings/sites', '/settings/branding', '/settings/people', '/settings/integrations', '/settings/api', '/settings/usage'])
    expect(nav.querySelector('a[aria-current="page"]')?.textContent).toBe('Scoring')
    expect(host.querySelector('h1')?.textContent).toBe('Scoring')
  } finally {
    done()
  }
})

it('says the workspace has its own split beside Reset to defaults, and only then', async () => {
  const own = await render({ ...ownerDefault, score_split: { coverage: 70, usage: 10, structure: 20 } })
  try {
    expect(own.host.textContent).toContain('Your workspace uses its own split. The default is 65 / 10 / 25.')
    expect(own.host.textContent).not.toMatch(/custom weights/i)
  } finally {
    own.done()
  }
  const plain = await render(ownerDefault)
  try {
    expect(plain.host.textContent).not.toContain('Your workspace uses its own split')
  } finally {
    plain.done()
  }
})

it('keeps the open section as it is when the window crosses the phone width', async () => {
  // A fake media query the test can flip, as a window resized across 640 px would.
  let matches = false
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', () => ({
    get matches() { return matches },
    addEventListener: (_: string, f: () => void) => listeners.add(f),
    removeEventListener: (_: string, f: () => void) => listeners.delete(f),
  }))
  const { host, done } = await render(ownerDefault)
  try {
    const coverage = () => host.querySelector<HTMLInputElement>('input[aria-label="Coverage weight"]')!
    await act(async () => setNumber(coverage(), '70'))
    const before = coverage()
    expect(before.value).toBe('70')
    matches = true
    await act(async () => listeners.forEach((f) => f()))
    expect(host.querySelector('nav[aria-label="Settings"]')).toBeNull()
    expect(coverage()).toBe(before)
    expect(coverage().value).toBe('70')
  } finally {
    done()
  }
})

it('keeps keyboard focus on a phone: on the section heading going in, on its link coming back', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }))
  const { host, done } = await render(ownerDefault, '/settings')
  try {
    const link = host.querySelector<HTMLAnchorElement>('a[href="/settings/scoring"]')!
    link.focus()
    await act(async () => link.click())
    expect(document.activeElement?.tagName).toBe('H1')
    expect(document.activeElement?.textContent).toBe('Scoring')
    const back = host.querySelector<HTMLAnchorElement>('a[href="/settings"]')!
    await act(async () => back.click())
    expect(document.activeElement).toBe(host.querySelector('a[href="/settings/scoring"]'))
  } finally {
    done()
  }
})

it('on a phone, focuses the section heading when arriving from elsewhere with focus lost', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }))
  ;(document.activeElement as HTMLElement | null)?.blur()
  const { done } = await render(ownerDefault, '/settings/scoring')
  try {
    expect(document.activeElement?.tagName).toBe('H1')
  } finally {
    done()
  }
})

it('on a phone, an unknown section with odd characters goes back to the list without throwing', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }))
  const { host, done } = await render(ownerDefault, '/settings/a%22b')
  try {
    expect(host.querySelector('nav[aria-label="Settings"]')).not.toBeNull()
  } finally {
    done()
  }
})

it('keeps keyboard focus when the window crosses the phone width under a focused link', async () => {
  let matches = false
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', () => ({
    get matches() { return matches },
    addEventListener: (_: string, f: () => void) => listeners.add(f),
    removeEventListener: (_: string, f: () => void) => listeners.delete(f),
  }))
  const { host, done } = await render(ownerDefault)
  try {
    host.querySelector<HTMLAnchorElement>('a[href="/settings/scoring"]')!.focus()
    matches = true
    await act(async () => listeners.forEach((f) => f()))
    expect(document.activeElement?.tagName).toBe('H1')
    host.querySelector<HTMLAnchorElement>('a[href="/settings"]')!.focus()
    matches = false
    await act(async () => listeners.forEach((f) => f()))
    expect(document.activeElement).toBe(host.querySelector('a[href="/settings/scoring"]'))
  } finally {
    done()
  }
})

it('widening from the phone list opens the focused section and keeps focus on its link', async () => {
  let matches = true
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', () => ({
    get matches() { return matches },
    addEventListener: (_: string, f: () => void) => listeners.add(f),
    removeEventListener: (_: string, f: () => void) => listeners.delete(f),
  }))
  const { host, done } = await render(ownerDefault, '/settings')
  try {
    await act(async () => host.querySelector<HTMLAnchorElement>('a[href="/settings/sites"]')!.focus())
    matches = false
    await act(async () => listeners.forEach((f) => f()))
    const link = host.querySelector('a[href="/settings/sites"]')
    expect(link?.getAttribute('aria-current')).toBe('page')
    expect(document.activeElement).toBe(link)
  } finally {
    done()
  }
})

it('opening a section from the phone list, then widening and going back to the list address, opens the first section', async () => {
  let matches = true
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', () => ({
    get matches() { return matches },
    addEventListener: (_: string, f: () => void) => listeners.add(f),
    removeEventListener: (_: string, f: () => void) => listeners.delete(f),
  }))
  vi.spyOn(api, 'get').mockResolvedValue(ownerDefault)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const router = createMemoryRouter([{ path: '/settings/:section?', element: <Settings /> }], { initialEntries: ['/settings'] })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<RouterProvider router={router} />))
  try {
    const sites = host.querySelector<HTMLAnchorElement>('a[href="/settings/sites"]')!
    await act(async () => sites.focus())
    await act(async () => sites.click())
    expect(router.state.location.pathname).toBe('/settings/sites')
    matches = false
    await act(async () => listeners.forEach((f) => f()))
    // Browser Back, to the list's own history entry.
    await act(async () => { await router.navigate(-1) })
    expect(router.state.location.pathname).toBe('/settings/workspace')
  } finally {
    act(() => root.unmount())
    host.remove()
  }
})

it('keeps an unsaved split while another section is looked at', async () => {
  const { host, done } = await render(ownerDefault)
  try {
    const coverage = () => host.querySelector<HTMLInputElement>('input[aria-label="Coverage weight"]')!
    await act(async () => setNumber(coverage(), '70'))
    await act(async () => host.querySelector<HTMLAnchorElement>('a[href="/settings/sites"]')!.click())
    expect(host.querySelector('input[aria-label="Coverage weight"]')).toBeNull()
    await act(async () => host.querySelector<HTMLAnchorElement>('a[href="/settings/scoring"]')!.click())
    expect(coverage().value).toBe('70')
  } finally {
    done()
  }
})
