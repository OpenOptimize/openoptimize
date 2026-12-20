// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api, showingWorkspace, WORKSPACE_MOVED } from '../src/lib/api'
import { Guests } from '../src/components/Guests'

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const guest = (id: string, assigned: boolean) => ({ id, name: id, email: `${id}@example.com`, assigned })

afterEach(() => {
  showingWorkspace(null)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('changes one guest at a time, so an older answer never undoes a newer change', async () => {
  let answer!: (r: Response) => void
  const fetch = vi.fn()
    .mockResolvedValueOnce(reply(200, [guest('ann', false), guest('bob', false)]))
    .mockImplementationOnce(() => new Promise<Response>((resolve) => { answer = resolve }))
  vi.stubGlobal('fetch', fetch)
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  const root = document.createElement('div')
  document.body.append(root)
  await act(async () => { createRoot(root).render(<Guests briefId="b1" />) })
  const [ann, bob] = [...root.querySelectorAll<HTMLInputElement>('input[type=checkbox]')]
  await act(async () => { ann!.click() })
  expect(bob!.disabled).toBe(true)
  await act(async () => { bob!.click() })
  expect(fetch).toHaveBeenCalledTimes(2)
  await act(async () => { answer(reply(200, [guest('ann', true), guest('bob', false)])) })
  expect(bob!.disabled).toBe(false)
})

it('names the workspace this tab shows on reads as well as writes', async () => {
  const fetch = vi.fn().mockResolvedValue(reply(412, { detail: 'This tab shows a different workspace' }))
  vi.stubGlobal('fetch', fetch)
  const moved = vi.fn()
  window.addEventListener(WORKSPACE_MOVED, moved)
  showingWorkspace('w1')
  await expect(api.get('/workspace/settings')).rejects.toThrow('This tab shows a different workspace')
  expect((fetch.mock.calls[0][1] as RequestInit).headers).toMatchObject({ 'X-Workspace': 'w1' })
  expect(moved).toHaveBeenCalledTimes(1)
  window.removeEventListener(WORKSPACE_MOVED, moved)
})
