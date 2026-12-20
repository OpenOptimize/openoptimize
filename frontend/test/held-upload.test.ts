// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { ApiError, WORKSPACE_BACK } from '../src/lib/api'
import { Abandoned, sendWhenHere } from '../src/lib/held-upload'

const file = new File(['x'], 'a.png', { type: 'image/png' })
const moved = () => Promise.reject(new ApiError(412, 'This tab shows a different workspace'))
const flush = () => new Promise((r) => setTimeout(r, 0))

it('sends an image refused by a stale tab again once the tab works in its workspace again', async () => {
  const send = vi.fn().mockImplementationOnce(moved).mockResolvedValueOnce('/api/uploads/1')
  const sent = sendWhenHere(send, file, () => false, new AbortController().signal)
  await flush()
  expect(send).toHaveBeenCalledTimes(1)
  window.dispatchEvent(new Event(WORKSPACE_BACK))
  await expect(sent).resolves.toBe('/api/uploads/1')
  expect(send).toHaveBeenCalledTimes(2)
})

it('waits again if it is refused again, then sends', async () => {
  const send = vi.fn().mockImplementationOnce(moved).mockImplementationOnce(moved).mockResolvedValueOnce('/api/uploads/1')
  const sent = sendWhenHere(send, file, () => false, new AbortController().signal)
  await flush()
  window.dispatchEvent(new Event(WORKSPACE_BACK))
  await flush()
  window.dispatchEvent(new Event(WORKSPACE_BACK))
  await expect(sent).resolves.toBe('/api/uploads/1')
  expect(send).toHaveBeenCalledTimes(3)
})

it('never sends an image whose editor closed while it waited', async () => {
  const send = vi.fn().mockImplementationOnce(moved).mockResolvedValue('/api/uploads/1')
  const closing = new AbortController()
  const sent = sendWhenHere(send, file, () => false, closing.signal)
  await flush()
  closing.abort()
  await expect(sent).rejects.toBeInstanceOf(Abandoned)
  window.dispatchEvent(new Event(WORKSPACE_BACK))
  await flush()
  expect(send).toHaveBeenCalledTimes(1)
})

it('never sends an image whose place in the draft went while it waited', async () => {
  let gone = false
  const send = vi.fn().mockImplementationOnce(moved).mockResolvedValue('/api/uploads/1')
  const sent = sendWhenHere(send, file, () => gone, new AbortController().signal)
  await flush()
  gone = true
  window.dispatchEvent(new Event(WORKSPACE_BACK))
  await expect(sent).rejects.toBeInstanceOf(Abandoned)
  expect(send).toHaveBeenCalledTimes(1)
})

it('passes on any other failure at once', async () => {
  const send = vi.fn().mockRejectedValue(new ApiError(413, 'Too big'))
  await expect(sendWhenHere(send, file, () => false, new AbortController().signal)).rejects.toThrow('Too big')
})
