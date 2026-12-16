// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Head } from '../src/components/Head'
import { Dialog, DialogContent, DialogTitle } from '../src/components/ui/dialog'
import { api } from '../src/lib/api'
import { Briefs } from '../src/screens/Briefs'
import { People } from '../src/screens/People'
import { SharedLinks } from '../src/screens/SharedLinks'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
async function mount(node: React.ReactNode) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  await act(async () => root?.render(node))
  return host
}
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

describe('narrow-window layout', () => {
  it('omits the empty action wrapper in Head when there are no actions', () => {
    const plain = renderToStaticMarkup(<Head title="Account" sub="Details" />)
    expect(plain).not.toContain('ml-auto')
    const withAction = renderToStaticMarkup(<Head title="People" sub="Details"><button>Invite</button></Head>)
    expect(withAction).toContain('Invite')
    expect(withAction).toContain('max-sm:basis-full')
  })

  it('keeps wide lists inside keyboard-scrollable regions on Briefs, SharedLinks and People', async () => {
    const get = vi.spyOn(api, 'get')
    get.mockResolvedValueOnce({
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      counts: { all: 0, building: 0, choosing: 0, ready: 0, failed: 0 },
      stats: { briefs: 0, at_target: 0, with_writer: 0, average_score: null },
    })
    let host = await mount(<MemoryRouter><Briefs /></MemoryRouter>)
    expect(host.querySelector('[role="region"][tabindex="0"][aria-label="Briefs list"]')).not.toBeNull()

    act(() => root?.unmount())
    document.body.innerHTML = ''
    get.mockResolvedValueOnce([])
    host = await mount(<MemoryRouter><SharedLinks /></MemoryRouter>)
    expect(host.querySelector('[role="region"][tabindex="0"][aria-label="Shared links"]')).not.toBeNull()

    act(() => root?.unmount())
    document.body.innerHTML = ''
    get.mockResolvedValueOnce({ me: 'u1', can_manage: true, members: [], invites: [] })
    host = await mount(<MemoryRouter><People /></MemoryRouter>)
    expect(host.querySelector('[role="region"][tabindex="0"][aria-label="Workspace people"]')).not.toBeNull()
  })

  it('bounds dialogs to the viewport height so tall dialogs can scroll', async () => {
    await mount(
      <Dialog open>
        <DialogContent>
          <DialogTitle>Share with a writer</DialogTitle>
        </DialogContent>
      </Dialog>,
    )
    const popup = document.body.querySelector('[data-slot="dialog-content"]')
    expect(popup?.className).toContain('max-h-[calc(100dvh-2rem)]')
    expect(popup?.className).toContain('overflow-y-auto')
    expect(popup?.className).toContain('overscroll-contain')
  })
})
