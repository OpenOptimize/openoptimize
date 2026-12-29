// @vitest-environment jsdom
// What the editor screens keep asking for once a brief or shared link has answered.
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { BriefEditor } from '../src/screens/BriefEditor'
import { Shared } from '../src/screens/Shared'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const gone = () => reply(404, { detail: 'Not found' })
const building = () => reply(200, { id: 'b', keyword: 'rye bread', status: 'building', progress: 'Reading pages', error: '', target: 70, folder: null, writer_brief: { doc: { type: 'doc', content: [{ type: 'paragraph' }] }, revision: 0 } })

let root: Root | undefined
let host: HTMLDivElement
/** Answers each request in turn; the last one repeats. */
let answers: (() => Response | Promise<Response>)[]
let asked: string[]

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }))
  asked = []
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    // The folders to choose from while a brief builds are asked for once, apart from the brief.
    if (path === '/api/folders' || path === '/api/tags') return reply(200, [])
    asked.push(path)
    return (answers.length > 1 ? answers.shift()! : answers[0])()
  }))
})

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  root = undefined
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function open(address: string) {
  const router = createMemoryRouter(
    [{ path: '/briefs/:id', element: <BriefEditor /> }, { path: '/s/:token', element: <Shared /> }],
    { initialEntries: [address] },
  )
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => root!.render(<RouterProvider router={router} />))
  return router
}

// A second at a time, so React renders between timer ticks, as it would.
async function wait(ms: number) {
  for (let passed = 0; passed < ms; passed += 1000) await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
}

it.each([
  ['a brief', '/briefs/b', '/api/briefs/b', 'That brief does not exist.'],
  ['a shared link', '/s/dead', '/api/shared/dead', 'This link is no longer active.'],
])('asks once for %s that answers 404', async (_, address, path, said) => {
  answers = [gone]
  await open(address)
  await wait(20000)
  expect(asked).toEqual([path])
  expect(host.textContent).toContain(said)
})

it.each(['/briefs/b', '/s/live'])('stops once a building brief at %s answers 404', async (address) => {
  answers = [building, gone]
  await open(address)
  await wait(20000)
  expect(asked).toHaveLength(2)
})

it.each(['/briefs/b', '/s/live'])('keeps asking %s while the server is down', async (address) => {
  answers = [() => Promise.reject(new TypeError('Failed to fetch')), () => reply(502, {}), building]
  await open(address)
  await wait(6000)
  expect(asked).toHaveLength(4)
  expect(host.textContent).toContain('rye bread')
})

it('asks again for the next brief after a missing one, and retries it', async () => {
  answers = [gone]
  const router = await open('/briefs/missing')
  answers = [() => reply(502, {}), building]
  await act(async () => { await router.navigate('/briefs/b') })
  await wait(2000)
  expect(asked).toEqual(['/api/briefs/missing', '/api/briefs/b', '/api/briefs/b'])
})
