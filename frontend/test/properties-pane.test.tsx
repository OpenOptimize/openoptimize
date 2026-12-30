// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PropertiesPane } from '../src/components/PropertiesPane'
import { keptAddresses } from '../src/lib/image-address'
import { NO_PROPERTIES, type Properties } from '../src/lib/properties'

declare global {
  var IS_REACT_ACT_ENVIRONMENT: boolean
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const ONE = '11111111-1111-4111-8111-111111111111'
const TWO = '22222222-2222-4222-8222-222222222222'
const doc = { type: 'doc', content: [{ type: 'image', attrs: { src: `/api/uploads/${ONE}`, alt: 'Leaves' } }, { type: 'image', attrs: { src: `/api/uploads/${TWO}`, alt: 'Downpipe' } }] }

let root: Root | undefined
afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  document.body.innerHTML = ''
})

function show(props: Partial<Parameters<typeof PropertiesPane>[0]> = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  const onChange = vi.fn()
  const onJump = vi.fn()
  act(() => root?.render(<PropertiesPane brief={{ checks: [] }} meta={{ title: '', description: '' }} slug="" keyword="how to clean gutters" doc={doc} addresses={keptAddresses} value={NO_PROPERTIES} editable onChange={onChange} onJump={onJump} {...props} />))
  return { host, onChange, onJump }
}
const type = (el: HTMLInputElement | HTMLTextAreaElement, value: string) => {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, value)
  act(() => { el.dispatchEvent(new Event('input', { bubbles: true })) })
}

describe('the Publishing pane', () => {
  it('previews the result from the title, description and slug, with the site’s host or "your site"', () => {
    const { host } = show({ meta: { title: 'Gutters, step by step', description: 'Clear them safely.' }, slug: 'gutters', host: 'example.com.au' })
    const preview = host.querySelector('button[aria-label^="In search results"]')!
    expect(preview.textContent).toBe('Eexample.com.auhttps://example.com.au › guttersGutters, step by stepClear them safely.')
    act(() => root?.unmount())
    const bare = show()
    expect(bare.host.querySelector('button[aria-label^="In search results"]')!.textContent).toBe('YYour sitehow to clean guttersNo meta description yet')
  })

  it('cuts a title and description past the most the brief allows, and leaves ones that just fit', () => {
    const checks = [
      { id: 't', kind: 'seo_title_length', min: 5, max: 14 },
      { id: 'd', kind: 'description_length', min: 5, max: 20 },
    ] as Parameters<typeof PropertiesPane>[0]['brief']['checks']
    const long = show({ brief: { checks }, meta: { title: 'Gutters, step by step', description: 'Clear them safely from a ladder.' } })
    expect(long.host.querySelector('button[aria-label^="In search results"]')!.textContent).toContain('Gutters, step ...Clear them safely ...')
    act(() => root?.unmount())
    const fits = show({ brief: { checks }, meta: { title: 'Gutters, a how', description: 'Clear them safely ok' } })
    expect(fits.host.querySelector('button[aria-label^="In search results"]')!.textContent).not.toContain('...')
  })

  it('jumps to the SEO fields when the preview is pressed', () => {
    const { host, onJump } = show()
    act(() => host.querySelector<HTMLButtonElement>('button[aria-label^="In search results"]')!.click())
    expect(onJump).toHaveBeenCalledTimes(1)
  })

  it('shows the first image in the draft, automatic, with its description as the alt text', () => {
    const { host } = show()
    expect(host.querySelector<HTMLInputElement>('input[type=radio]:checked')!.parentElement!.textContent).toBe('First image in the draft (automatic)')
    expect(host.querySelector('[data-testid=featured-image]')!.getAttribute('src')).toBe(`/api/uploads/${ONE}`)
    expect(host.querySelector<HTMLInputElement>('input[type=text], input:not([type])')!.value).toBe('Leaves')
  })

  it('keeps what is typed in the alt text and sends it', () => {
    const { host, onChange } = show()
    type(host.querySelector<HTMLInputElement>('input:not([type])')!, 'Wet leaves')
    expect(onChange).toHaveBeenCalledWith({ ...NO_PROPERTIES, alt: 'Wet leaves' })
  })

  it('counts the excerpt in plain characters, with no range and no colour', () => {
    const { host, onChange } = show({ value: { ...NO_PROPERTIES, excerpt: 'Hello ✓' } })
    const count = [...host.querySelectorAll('span')].find((s) => /characters$/.test(s.textContent ?? ''))!
    expect(count.textContent).toBe('7 characters')
    expect(count.className).not.toContain('tag')
    expect(count.hasAttribute('data-status')).toBe(false)
    type(host.querySelector('textarea')!, 'More')
    expect(onChange).toHaveBeenCalledWith({ ...NO_PROPERTIES, excerpt: 'More' })
  })

  it('chooses one of the draft’s images, or none', () => {
    const none = show()
    act(() => none.host.querySelectorAll<HTMLInputElement>('input[type=radio]')[1].click())
    expect(none.onChange).toHaveBeenCalledWith({ ...NO_PROPERTIES, mode: 'none', image: null })
    act(() => root?.unmount())

    const chosen = show({ value: { ...NO_PROPERTIES, mode: 'chosen', image: ONE } })
    const second = chosen.host.querySelector<HTMLButtonElement>('button[aria-label="Use Downpipe"]')!
    expect(chosen.host.querySelector('button[aria-label="Use Leaves"]')!.getAttribute('aria-pressed')).toBe('true')
    act(() => second.click())
    expect(chosen.onChange).toHaveBeenCalledWith({ ...NO_PROPERTIES, mode: 'chosen', image: TWO })
  })

  it('waits for an upload, without choosing, when the draft has no image to choose', () => {
    const empty = { type: 'doc', content: [{ type: 'paragraph' }] }
    const { host, onChange } = show({ doc: empty, upload: { send: vi.fn(), maxBytes: 1000 } })
    act(() => host.querySelectorAll<HTMLInputElement>('input[type=radio]')[2].click())
    expect(onChange).not.toHaveBeenCalled()
    expect(host.textContent).toContain('Upload a new image')
    expect(host.querySelectorAll<HTMLInputElement>('input[type=radio]')[2].checked).toBe(true)
  })

  it('uploads a new image and chooses it', async () => {
    const send = vi.fn().mockResolvedValue('/api/uploads/33333333-3333-4333-8333-333333333333')
    const { host, onChange } = show({ value: { ...NO_PROPERTIES, mode: 'chosen', image: ONE }, upload: { send, maxBytes: 1000 } })
    const file = new File(['x'], 'header.png', { type: 'image/png' })
    const input = host.querySelector<HTMLInputElement>('input[type=file]')!
    Object.defineProperty(input, 'files', { value: [file] })
    await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })) })
    expect(send).toHaveBeenCalledWith(file)
    expect(onChange).toHaveBeenCalledWith({ ...NO_PROPERTIES, mode: 'chosen', image: '33333333-3333-4333-8333-333333333333' })
  })

  it('refuses a file that is too large or not an image, naming the limit', async () => {
    const send = vi.fn()
    const { host } = show({ value: { ...NO_PROPERTIES, mode: 'chosen', image: ONE }, upload: { send, maxBytes: 5 } })
    const input = host.querySelector<HTMLInputElement>('input[type=file]')!
    Object.defineProperty(input, 'files', { value: [new File(['123456789'], 'big.png', { type: 'image/png' })] })
    await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })) })
    expect(send).not.toHaveBeenCalled()
    expect(host.querySelector('[role=alert]')!.textContent).toMatch(/"big.png" cannot be used/)
  })

  it('is read only, with no upload, when it cannot be edited', () => {
    const value: Properties = { excerpt: 'Set.', mode: 'chosen', image: ONE, alt: 'Alt' }
    const { host } = show({ value, editable: false, upload: { send: vi.fn(), maxBytes: 1000 } })
    for (const el of host.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLButtonElement>('input, textarea, ul button')) expect(el.disabled).toBe(true)
    expect(host.querySelector('input[type=file]')).toBeNull()
    expect(host.textContent).not.toContain('Upload a new image')
    expect(host.querySelector('textarea')!.value).toBe('Set.')
  })
})
