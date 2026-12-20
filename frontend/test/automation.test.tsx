// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../src/lib/api'
import type { Automation as AutomationData } from '../src/lib/types'
import { Automation } from '../src/screens/Automation'

const owner: AutomationData = {
  can_manage: true,
  base_url: 'https://seo.example.com',
  tokens: [
    { id: 't1', name: 'Publishing script', prefix: 'oo_abcd', created: new Date().toISOString(), created_by: 'Sam', last_used: null, revoked: null },
    { id: 't2', name: 'Old script', prefix: 'oo_wxyz', created: new Date().toISOString(), created_by: 'Sam', last_used: null, revoked: new Date().toISOString() },
  ],
  webhooks: [{
    id: 'w1',
    url: 'https://example.com/hook',
    events: ['brief.ready', 'brief.failed'],
    created: new Date().toISOString(),
    revoked: null,
    last_delivery: { id: 'd1', event: 'brief.ready', brief_id: 'b1', status: 'delivered', attempts: 1, response_code: 200, error: '', created: new Date().toISOString(), last_attempt: new Date().toISOString(), next_attempt: null },
  }],
}

async function render(data: AutomationData) {
  vi.spyOn(api, 'get').mockResolvedValue(data)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<Automation />))
  return { host, done: () => { act(() => root.unmount()); host.remove() } }
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('shows an owner their tokens, webhooks and the API address', async () => {
  const { host, done } = await render(owner)
  try {
    const text = host.textContent ?? ''
    expect(text).toContain('https://seo.example.com/api/v1')
    expect(text).toContain('oo_abcd…')
    expect(text).toContain('Revoked')
    expect(text).toContain('https://example.com/hook')
    expect(text).toContain('Delivered')
    expect(host.querySelector('a[href="https://docs.openoptimize.io/api"]')).not.toBeNull()
    // A revoked token cannot be revoked again; the active one can.
    expect([...host.querySelectorAll('button')].filter((b) => b.textContent === 'Revoke')).toHaveLength(1)
  } finally {
    done()
  }
})

it('tells a member that only an owner can manage these', async () => {
  const { host, done } = await render({ can_manage: false, base_url: 'https://seo.example.com', tokens: [], webhooks: [] })
  try {
    expect(host.textContent).toContain('Only an owner or admin can make tokens and webhooks.')
    expect(host.textContent).not.toContain('New token')
  } finally {
    done()
  }
})
