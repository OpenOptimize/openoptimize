// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api, ApiError } from '../src/lib/api'
import type { MadeInvite, People as PeopleData } from '../src/lib/types'
import { People } from '../src/screens/People'

const people: PeopleData = {
  can_manage: true,
  can_email: true,
  can_own: true,
  my_role: 'owner',
  removed: [],
  me: 'sam',
  members: [{ id: 'sam', email: 'sam@example.com', name: 'Sam', role: 'owner', joined: new Date().toISOString() }],
  invites: [],
}
const made: MadeInvite = {
  token: 't'.repeat(43),
  expires: new Date(Date.now() + 7 * 86_400_000).toISOString(),
  invite: { id: 'inv', email: 'alex@example.com', role: 'member', created: new Date().toISOString(), expires: new Date().toISOString() },
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

function button(name: string): HTMLButtonElement {
  const found = [...document.querySelectorAll('button')].find((b) => b.textContent?.trim() === name)
  if (!found) throw new Error(`No ${name} button`)
  return found
}

it('keeps the invite dialog open while an email is sending, so a failure is not lost', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.spyOn(api, 'get').mockResolvedValue(people)
  let fail: (e: Error) => void = () => {}
  vi.spyOn(api, 'post').mockImplementation((path: string) => {
    if (path === '/invites') return Promise.resolve(made) as never
    return new Promise((_, reject) => { fail = reject }) as never
  })
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<People />))
    await act(async () => button('Invite').click())
    const email = document.querySelector<HTMLInputElement>('input[type="email"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(email, 'alex@example.com')
      email.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => button('Create invite link').closest('form')!.requestSubmit())
    await act(async () => button('Send by email').click())

    const done = button('Done')
    expect(done.disabled).toBe(true)
    await act(async () => {
      done.click()
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    expect(document.querySelector('input[aria-label="Invite link"]')).not.toBeNull()

    await act(async () => fail(new ApiError(502, 'The email could not be sent.')))
    expect(document.body.textContent).toContain('The email could not be sent.')
    expect(button('Done').disabled).toBe(false)
  } finally {
    act(() => root.unmount())
  }
})
