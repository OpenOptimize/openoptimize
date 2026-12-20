// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api, ApiError, WORKSPACE_BACK } from '../src/lib/api'
import { SessionGate, useSession } from '../src/lib/session'
import { useLoad } from '../src/lib/useLoad'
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

function Shown({ load }: { load: () => Promise<string> }) {
  const { data, error } = useLoad(load, [])
  return <p>{error ? `failed ${error.status}` : data ?? 'loading'}</p>
}

it('loads again a screen refused by a stale tab once the tab works in its workspace again', async () => {
  const load = vi.fn().mockRejectedValueOnce(new ApiError(412, 'Moved')).mockResolvedValue('settings')
  const host = await mount(<Shown load={load} />)
  expect(host.textContent).toBe('failed 412')
  await act(async () => { window.dispatchEvent(new Event(WORKSPACE_BACK)) })
  expect(host.textContent).toBe('settings')
  expect(load).toHaveBeenCalledTimes(2)
})

it('leaves a screen that loaded as it is when the tab works in its workspace again', async () => {
  const load = vi.fn().mockResolvedValue('editor')
  await mount(<Shown load={load} />)
  await act(async () => { window.dispatchEvent(new Event(WORKSPACE_BACK)) })
  expect(load).toHaveBeenCalledTimes(1)
})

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
