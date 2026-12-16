// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useWriterBriefOpen } from '../src/components/WriterBrief'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})

function Toggle() {
  const [open, setOpen] = useWriterBriefOpen()
  return <button aria-expanded={open} onClick={() => setOpen(!open)}>Writer’s brief</button>
}

describe('useWriterBriefOpen', () => {
  it('folds and opens when the browser will not store anything', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked') })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked') })
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    act(() => root?.render(<Toggle />))
    const button = host.querySelector('button')!
    expect(button.getAttribute('aria-expanded')).toBe('true')
    act(() => button.click())
    expect(button.getAttribute('aria-expanded')).toBe('false')
    act(() => button.click())
    expect(button.getAttribute('aria-expanded')).toBe('true')
  })

  it('folds when the browser reads a stored choice but will not store a new one', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockReturnValue('open')
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    act(() => root?.render(<Toggle />))
    const button = host.querySelector('button')!
    expect(button.getAttribute('aria-expanded')).toBe('true')
    act(() => button.click())
    expect(button.getAttribute('aria-expanded')).toBe('false')
  })
})
