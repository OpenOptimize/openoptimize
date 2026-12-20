// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api, ApiError } from '../src/lib/api'
import { SessionGate, useSession } from '../src/lib/session'
import { People } from '../src/screens/People'
import type { People as PeopleData } from '../src/lib/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

afterEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

async function mount(node: React.ReactNode) {
  const host = document.createElement('div')
  document.body.append(host)
  await act(async () => { createRoot(host).render(node) })
  return host
}

it('goes by the new role everywhere after someone changes their own', async () => {
  let role = 'owner'
  const people = (): PeopleData => ({
    can_manage: role === 'owner', can_email: false, can_own: role === 'owner', my_role: role as never, removed: [], me: 'sam', invites: [],
    members: [
      { id: 'sam', email: 'sam@example.com', name: 'Sam', role: role as never, joined: new Date().toISOString() },
      { id: 'kim', email: 'kim@example.com', name: 'Kim', role: 'owner', joined: new Date().toISOString() },
    ],
  })
  const get = vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/session') return { setup_needed: false, user: { id: 'sam', email: 'sam@example.com', name: 'Sam' }, workspace: { id: 'w1', name: 'W', role } } as never
    if (path === '/meta') return { builder: '0.6', scorer: '0.6' } as never
    return people() as never
  })
  vi.spyOn(api, 'patch').mockImplementation(async (_path: string, body: unknown) => {
    role = (body as { role: string }).role
    return {} as never
  })
  function Role() {
    return <output>{useSession().can('write') ? 'writes' : 'reads'}</output>
  }
  const host = await mount(
    <SessionGate setup={() => null} signIn={() => null}>
      <Role />
      <People />
    </SessionGate>,
  )
  expect(host.querySelector('output')!.textContent).toBe('writes')
  const mine = host.querySelector<HTMLSelectElement>('select[aria-label="Role for Sam"]')!
  await act(async () => {
    mine.value = 'viewer'
    mine.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(get.mock.calls.filter(([p]) => p === '/session')).toHaveLength(2)
  expect(host.querySelector('output')!.textContent).toBe('reads')
})

it('keeps this tab in its workspace when refreshing finds the session moved elsewhere', async () => {
  let workspace = { id: 'w1', name: 'Mine', role: 'owner' }
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/session') return { setup_needed: false, user: { id: 'u1', email: 'a@example.com', name: 'A' }, workspace } as never
    return { builder: 'x', scorer: 'x' } as never
  })
  let refresh: () => Promise<void> = async () => {}
  function Here() {
    const session = useSession()
    refresh = session.refresh
    return <output>{session.workspace.name}</output>
  }
  const host = await mount(<SessionGate setup={() => null} signIn={() => null}><Here /></SessionGate>)
  workspace = { id: 'w2', name: 'Other', role: 'viewer' }
  await act(async () => { await refresh() })
  expect(host.querySelector('output')!.textContent).toBe('Mine')
})

it('does not refresh the session when changing their own role fails', async () => {
  const get = vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/session') return { setup_needed: false, user: { id: 'sam', email: 'sam@example.com', name: 'Sam' }, workspace: { id: 'w1', name: 'W', role: 'owner' } } as never
    if (path === '/meta') return { builder: '0.6', scorer: '0.6' } as never
    return {
      can_manage: true, can_email: false, can_own: true, my_role: 'owner', removed: [], me: 'sam', invites: [],
      members: [
        { id: 'sam', email: 'sam@example.com', name: 'Sam', role: 'owner', joined: new Date().toISOString() },
        { id: 'kim', email: 'kim@example.com', name: 'Kim', role: 'owner', joined: new Date().toISOString() },
      ],
    } as never
  })
  vi.spyOn(api, 'patch').mockRejectedValue(new ApiError(500, 'Something went wrong. Try again.'))
  const host = await mount(<SessionGate setup={() => null} signIn={() => null}><People /></SessionGate>)
  const mine = host.querySelector<HTMLSelectElement>('select[aria-label="Role for Sam"]')!
  await act(async () => {
    mine.value = 'viewer'
    mine.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(get.mock.calls.filter(([p]) => p === '/session')).toHaveLength(1)
  expect(host.textContent).toContain('Something went wrong. Try again.')
})
