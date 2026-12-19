// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { CopyLink } from '../src/components/ShareDialog'

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

function render(token: string | null): HTMLButtonElement {
  const host = document.createElement('div')
  document.body.append(host)
  act(() => createRoot(host).render(<CopyLink token={token} />))
  return host.querySelector('button')!
}

it('copies the link address', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const button = render('abc')

  await act(async () => button.click())

  expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/s/abc`)
  expect(button.textContent).toBe('Copied')
})

it('says a link it cannot show cannot be copied', () => {
  const button = render(null)

  expect(button.disabled).toBe(true)
  expect(button.textContent).toBe('Can’t copy')
  expect(button.title).toContain('still opens')
})
