// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../src/lib/api'
import type { WorkspaceSettings } from '../src/lib/types'
import { Settings } from '../src/screens/Settings'

// The Sites section has its own browser tests (e2e/sites.pw.ts); these cover the score split.
vi.mock('../src/components/Sites', () => ({ Sites: () => null }))

const ownerDefault: WorkspaceSettings = {
  can_manage: true,
  score_split: { coverage: 65, usage: 10, structure: 25 },
  default_score_split: { coverage: 65, usage: 10, structure: 25 },
}

async function render(data: WorkspaceSettings) {
  vi.spyOn(api, 'get').mockResolvedValue(data)
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => root.render(<Settings />))
  return { host, done: () => { act(() => root.unmount()); host.remove() } }
}

function setNumber(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('lets an owner pick a preset, save a split and reset to defaults', async () => {
  const put = vi.spyOn(api, 'put').mockResolvedValue({
    ...ownerDefault,
    score_split: { coverage: 85, usage: 15, structure: 0 },
  })
  const { host, done } = await render(ownerDefault)
  try {
    const text = host.textContent ?? ''
    expect(text).toContain('Default')
    expect(text).toContain('No structure')
    expect(text).toContain('Coverage only')
    expect(text).toContain('No usage penalty')
    expect(text).toContain('Adds up to 100')

    const preset = [...host.querySelectorAll('button')].find((b) => b.textContent?.includes('No structure'))!
    await act(async () => { preset.click() })
    expect(preset.getAttribute('aria-pressed')).toBe('true')

    const save = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Save changes')!
    expect(save.disabled).toBe(false)
    await act(async () => { save.click() })
    expect(put).toHaveBeenCalledWith('/settings', { score_split: { coverage: 85, usage: 15, structure: 0 } })
    expect(host.textContent).toContain('Score split saved.')

    const reset = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Reset to defaults')!
    await act(async () => { reset.click() })
    const cov = host.querySelector<HTMLInputElement>('input[aria-label="Coverage weight"]')!
    const use = host.querySelector<HTMLInputElement>('input[aria-label="Usage weight"]')!
    const str = host.querySelector<HTMLInputElement>('input[aria-label="Structure weight"]')!
    expect([cov.value, use.value, str.value]).toEqual(['65', '10', '25'])
  } finally {
    done()
  }
})

it('blocks saving when the three parts do not add up to 100', async () => {
  const put = vi.spyOn(api, 'put')
  const { host, done } = await render(ownerDefault)
  try {
    const cov = host.querySelector<HTMLInputElement>('input[aria-label="Coverage weight"]')!
    await act(async () => { setNumber(cov, '50') })
    expect(host.textContent).toContain('Adds up to 85, needs 100')
    const save = [...host.querySelectorAll('button')].find((b) => b.textContent === 'Save changes')!
    expect(save.disabled).toBe(true)
    expect(put).not.toHaveBeenCalled()
  } finally {
    done()
  }
})

it('shows a member the current split without controls to change it', async () => {
  const { host, done } = await render({
    can_manage: false,
    score_split: { coverage: 85, usage: 15, structure: 0 },
    default_score_split: { coverage: 65, usage: 10, structure: 25 },
  })
  try {
    const text = host.textContent ?? ''
    expect(text).toContain('85%')
    expect(text).toContain('15%')
    expect(text).toContain('0%')
    expect(text).toContain('Only an owner or admin can change the workspace score split.')
    expect(host.querySelector('input[type="number"]')).toBeNull()
    expect([...host.querySelectorAll('button')].find((b) => b.textContent === 'Save changes')).toBeUndefined()
  } finally {
    done()
  }
})
