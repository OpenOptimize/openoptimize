// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api, ApiError, showingWorkspace, stoppedWriting, WORKSPACE_MOVED } from '../src/lib/api'
import { SessionGate } from '../src/lib/session'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const moved = () => reply(412, { detail: 'This tab shows a different workspace' })

afterEach(() => {
  stoppedWriting(true)
  showingWorkspace(null)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

it('stops sending writes and uploads once the session moved, and says so once', async () => {
  const fetch = vi.fn().mockResolvedValue(moved())
  vi.stubGlobal('fetch', fetch)
  const heard = vi.fn()
  window.addEventListener(WORKSPACE_MOVED, heard)
  showingWorkspace('w1')
  await expect(api.put('/briefs/b1/draft', {})).rejects.toMatchObject({ status: 412 })
  await expect(api.post('/briefs/b1/done', {})).rejects.toMatchObject({ status: 412 })
  await expect(api.upload('/briefs/b1/uploads', new File(['x'], 'a.png'))).rejects.toBeInstanceOf(ApiError)
  // Only the first write reached the server.
  expect(fetch).toHaveBeenCalledTimes(1)
  // Once for the stop, once more to say an upload was dropped.
  expect(heard.mock.calls.map(([e]) => (e as CustomEvent).detail)).toEqual([{ upload: false }, { upload: true }])
  window.removeEventListener(WORKSPACE_MOVED, heard)
})

it('moves the session back without naming the stale workspace', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(moved()).mockResolvedValue(reply(200, {}))
  vi.stubGlobal('fetch', fetch)
  showingWorkspace('w1')
  await expect(api.put('/briefs/b1/draft', {})).rejects.toMatchObject({ status: 412 })
  await api.workBackIn('w1')
  const [path, init] = fetch.mock.calls[1]!
  expect(path).toBe('/api/session/workspace')
  expect((init as RequestInit).headers).not.toHaveProperty('X-Workspace')
})

it('blocks the app, names both workspaces, says an upload was dropped, and reloads once back', async () => {
  let moved = false
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/session') {
      const workspace = moved ? { id: 'w2', name: 'Other', role: 'owner' } : { id: 'w1', name: 'Mine', role: 'owner' }
      return { setup_needed: false, user: { id: 'u1', email: 'a@example.com', name: 'A' }, workspace } as never
    }
    return { builder: 'x', scorer: 'x' } as never
  })
  const back = vi.spyOn(api, 'workBackIn').mockResolvedValue({} as never)
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  const host = document.createElement('div')
  document.body.append(host)
  await act(async () => {
    createRoot(host).render(<SessionGate setup={() => null} signIn={() => null}><button>inside</button></SessionGate>)
  })
  moved = true
  await act(async () => { window.dispatchEvent(new CustomEvent(WORKSPACE_MOVED, { detail: { upload: true } })) })
  const dialog = host.querySelector('[role="alertdialog"]')!
  expect(dialog.textContent).toContain('You switched to Other in another tab. Reload to keep working in Mine.')
  expect(dialog.textContent).toContain('An image that was uploading was not saved')
  expect(host.querySelector('[inert]')?.textContent).toBe('inside')
  await act(async () => { dialog.querySelector('button')!.click() })
  expect(back).toHaveBeenCalledWith('w1')
  expect(reload).toHaveBeenCalled()
})

it('reloads anyway when this workspace is no longer open to them', async () => {
  vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
    if (path === '/session') return { setup_needed: false, user: { id: 'u1', email: 'a@example.com', name: 'A' }, workspace: { id: 'w1', name: 'Mine', role: 'owner' } } as never
    return { builder: 'x', scorer: 'x' } as never
  })
  vi.spyOn(api, 'workBackIn').mockRejectedValue(new ApiError(404, 'Workspace not found'))
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  const host = document.createElement('div')
  document.body.append(host)
  await act(async () => {
    createRoot(host).render(<SessionGate setup={() => null} signIn={() => null}><p>inside</p></SessionGate>)
  })
  await act(async () => { window.dispatchEvent(new CustomEvent(WORKSPACE_MOVED, { detail: { upload: false } })) })
  await act(async () => { host.querySelector<HTMLButtonElement>('[role="alertdialog"] button')!.click() })
  expect(reload).toHaveBeenCalled()
})
