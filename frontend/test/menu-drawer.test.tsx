// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Shell } from '../src/components/Shell'
import { api } from '../src/lib/api'
import { SessionGate } from '../src/lib/session'
import type { Role } from '../src/lib/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

/** A window `width` px wide, as far as `useNarrow` can tell. */
function windowWidth(width: number) {
  vi.stubGlobal('matchMedia', (query: string) => {
    const under = 16 * Number(/width < ([\d.]+)rem/.exec(query)?.[1] ?? Infinity)
    return { matches: width < under, addEventListener() {}, removeEventListener() {} }
  })
}

async function shell(role: Role, width: number) {
  windowWidth(width)
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/session') return { setup_needed: false, user: { id: 'u1', email: 'a@example.com', name: 'A' }, workspace: { id: 'w1', name: 'W', role } } as never
    if (path === '/meta') return { builder: 'x', scorer: 'x' } as never
    return null as never
  })
  const host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root?.render(
      <MemoryRouter initialEntries={['/briefs']}>
        <SessionGate setup={() => null} signIn={() => null}>
          <Routes><Route element={<Shell />}><Route path="*" element={null} /></Route></Routes>
        </SessionGate>
      </MemoryRouter>,
    )
  })
  return host
}

/** The menu's items, by name: links and the New brief button. */
function items(region: Element) {
  return [...region.querySelectorAll('a.nav-item, button[title="New brief"]')].map((el) => el.textContent?.trim()).sort()
}

const ROLES: Role[] = ['owner', 'admin', 'member', 'viewer', 'guest']

describe('the phone menu drawer', () => {
  it.each(ROLES)('holds exactly what the rail shows a %s', async (role) => {
    const wide = await shell(role, 800)
    const rail = wide.querySelector('aside')!
    const onRail = items(rail)
    expect(onRail.length).toBeGreaterThan(0)
    act(() => root?.unmount())
    document.body.innerHTML = ''

    const phone = await shell(role, 390)
    expect(phone.querySelector('nav[aria-label="Content"]'), 'no rail on a phone').toBeNull()
    const button = phone.querySelector<HTMLButtonElement>('button[aria-label="Menu"]')!
    expect(button.getAttribute('aria-expanded')).toBe('false')
    await act(async () => button.click())
    expect(button.getAttribute('aria-expanded')).toBe('true')
    const drawer = phone.querySelector('aside[aria-label="Menu"]')!
    expect(items(drawer)).toEqual(onRail)
  })

  it('shows a guest My briefs and none of the workspace screens', async () => {
    const host = await shell('guest', 390)
    await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="Menu"]')!.click())
    expect(items(host.querySelector('aside[aria-label="Menu"]')!)).toEqual(['Briefs', 'My briefs'])
  })

  it('shows a viewer the briefs, scoring and settings, and no New brief', async () => {
    const host = await shell('viewer', 390)
    await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="Menu"]')!.click())
    expect(items(host.querySelector('aside[aria-label="Menu"]')!)).toEqual(['Briefs', 'Scoring', 'Settings'])
  })
})
