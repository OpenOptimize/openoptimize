// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { WorkspaceData } from '../src/components/WorkspaceData'
import { api } from '../src/lib/api'
import type { WorkspaceExports } from '../src/lib/types'

const ready: WorkspaceExports = {
  workspace: 'Acme content',
  workspace_id: 'ws-1',
  hours: 24,
  exports: [{
    id: 'e1',
    status: 'ready',
    error: '',
    file_name: 'openoptimize-acme-content-2026-12-18.zip',
    size: 2_400_000,
    created: '2026-12-18T01:00:00Z',
    finished: '2026-12-18T01:01:00Z',
    expires: '2026-12-19T01:01:00Z',
  }],
}

async function render(data: WorkspaceExports) {
  vi.spyOn(api, 'get').mockResolvedValue(data)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<WorkspaceData />))
  return { host, done: () => { act(() => root.unmount()); host.remove() } }
}

function type(input: HTMLInputElement, value: string) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('offers a ready export as a download for its owner', async () => {
  const { host, done } = await render(ready)
  try {
    const link = host.querySelector<HTMLAnchorElement>('a[href="/api/workspace/exports/e1/download"]')
    expect(link?.textContent).toContain('Download')
    expect(host.textContent).toContain('2.3 MB')
    expect(host.textContent).toContain('works for 24 hours')
  } finally {
    done()
  }
})

it('deletes only once the workspace name is typed', async () => {
  const post = vi.spyOn(api, 'post').mockRejectedValue(new Error('stop'))
  const { done } = await render(ready)
  try {
    const open = [...document.querySelectorAll('button')].find((b) => b.textContent?.includes('Delete workspace…'))!
    await act(async () => { open.click() })
    expect(document.body.textContent).toContain('It cannot be undone.')
    expect(document.body.textContent).toContain('export the workspace first')
    const confirm = [...document.querySelectorAll('button')].find((b) => b.textContent?.includes('Delete workspace for good'))!
    expect(confirm.disabled).toBe(true)
    const input = document.querySelector<HTMLInputElement>('[role="dialog"] input')!
    await act(async () => { type(input, 'acme content') })
    expect(confirm.disabled).toBe(true)
    await act(async () => { type(input, 'Acme content') })
    expect(confirm.disabled).toBe(false)
    await act(async () => { confirm.click() })
    expect(post).toHaveBeenCalledWith('/workspace/delete', { workspace: 'ws-1', name: 'Acme content' })
  } finally {
    done()
  }
})

it('will not delete a different workspace that a background check swapped in', async () => {
  // Workspace A has an export being made, so the page checks back every three seconds.
  const building: WorkspaceExports = {
    workspace: 'My workspace',
    workspace_id: 'ws-a',
    hours: 24,
    exports: [{ ...ready.exports[0], id: 'e2', status: 'building', expires: null, finished: null }],
  }
  vi.useFakeTimers()
  const post = vi.spyOn(api, 'post').mockResolvedValue(undefined)
  const { done } = await render(building)
  try {
    const open = [...document.querySelectorAll('button')].find((b) => b.textContent?.includes('Delete workspace…'))!
    await act(async () => { open.click() })
    const input = document.querySelector<HTMLInputElement>('[role="dialog"] input')!
    await act(async () => { type(input, 'My workspace') })
    const confirm = [...document.querySelectorAll('button')].find((b) => b.textContent?.includes('Delete workspace for good'))!
    expect(confirm.disabled).toBe(false)

    // Another tab signs in to workspace B, with the same name. The next check sees B.
    const get = vi.spyOn(api, 'get').mockResolvedValue({ ...building, workspace_id: 'ws-b' })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(get).toHaveBeenCalled()

    expect(document.body.textContent).toContain('This page now shows a different workspace.')
    expect(confirm.disabled).toBe(true)
    const form = document.querySelector<HTMLFormElement>('[role="dialog"] form')!
    await act(async () => { form.requestSubmit() })
    expect(post).not.toHaveBeenCalled()
  } finally {
    done()
    vi.useRealTimers()
  }
})

it('will not delete a workspace other than the one the page was loaded for', async () => {
  // The page was loaded for workspace A, which has an export being made.
  const building: WorkspaceExports = {
    workspace: 'My workspace',
    workspace_id: 'ws-a',
    hours: 24,
    exports: [{ ...ready.exports[0], id: 'e2', status: 'building', expires: null, finished: null }],
  }
  vi.useFakeTimers()
  const post = vi.spyOn(api, 'post').mockResolvedValue(undefined)
  vi.spyOn(api, 'get').mockResolvedValue(building)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<WorkspaceData signedIn={{ id: 'ws-a', name: 'My workspace' }} />))
  try {
    // Another tab signs in to workspace B, with the same name. The check sees B before
    // the dialog is ever opened.
    vi.spyOn(api, 'get').mockResolvedValue({ ...building, workspace_id: 'ws-b' })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })

    const open = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('Delete workspace…'))!
    expect(open.disabled).toBe(true)
    expect(host.textContent).toContain('Reload this page before deleting anything.')
    await act(async () => { open.click() })
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(post).not.toHaveBeenCalled()
  } finally {
    act(() => root.unmount())
    host.remove()
    vi.useRealTimers()
  }
})

it('sends the workspace the page was loaded for when it starts an export', async () => {
  const post = vi.spyOn(api, 'post').mockResolvedValue({ ...ready.exports[0], id: 'e3', status: 'queued' })
  vi.spyOn(api, 'get').mockResolvedValue(ready)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<WorkspaceData signedIn={{ id: 'ws-1', name: 'Acme content' }} />))
  try {
    const start = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('Export workspace'))!
    await act(async () => { start.click() })
    expect(post).toHaveBeenCalledWith('/workspace/exports', { workspace: 'ws-1' })
  } finally {
    act(() => root.unmount())
    host.remove()
  }
})

it('will not export a workspace other than the one the page was loaded for', async () => {
  // Workspace A has an export being made, so the page checks back every three seconds.
  const building: WorkspaceExports = {
    workspace: 'My workspace',
    workspace_id: 'ws-a',
    hours: 24,
    exports: [{ ...ready.exports[0], id: 'e2', status: 'building', expires: null, finished: null }],
  }
  vi.useFakeTimers()
  const post = vi.spyOn(api, 'post').mockResolvedValue(undefined)
  vi.spyOn(api, 'get').mockResolvedValue(building)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<WorkspaceData signedIn={{ id: 'ws-a', name: 'My workspace' }} />))
  try {
    // Another tab signs in to workspace B, which has nothing being made.
    vi.spyOn(api, 'get').mockResolvedValue({ ...ready, workspace: 'My workspace', workspace_id: 'ws-b' })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })

    const start = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('Export workspace'))!
    expect(start.disabled).toBe(true)
    expect(host.textContent).toContain('Reload this page before exporting.')
    await act(async () => { start.click() })
    expect(post).not.toHaveBeenCalled()
  } finally {
    act(() => root.unmount())
    host.remove()
    vi.useRealTimers()
  }
})

it('offers no download from a page left open on another workspace', async () => {
  const building: WorkspaceExports = {
    workspace: 'My workspace',
    workspace_id: 'ws-a',
    hours: 24,
    exports: [{ ...ready.exports[0], id: 'e2', status: 'building', expires: null, finished: null }],
  }
  vi.useFakeTimers()
  vi.spyOn(api, 'get').mockResolvedValue(building)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<WorkspaceData signedIn={{ id: 'ws-a', name: 'My workspace' }} />))
  try {
    // Another tab signs in to workspace B, which has an archive ready.
    vi.spyOn(api, 'get').mockResolvedValue({ ...ready, workspace: 'My workspace', workspace_id: 'ws-b' })
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(host.querySelector('a[href*="/download"]')).toBeNull()
    expect(host.textContent).not.toContain(ready.exports[0].file_name)
  } finally {
    act(() => root.unmount())
    host.remove()
    vi.useRealTimers()
  }
})
