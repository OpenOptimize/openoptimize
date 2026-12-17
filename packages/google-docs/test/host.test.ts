// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { createHostBridge, HOST_VERSION } from '../src/host'

type Fn = (...args: unknown[]) => unknown

// A stand-in for google.script.run that answers each call from the given Code.gs functions.
function installRunner(functions: Record<string, Fn>) {
  const makeRunner = (onSuccess?: (value: unknown) => void, onFailure?: (error: unknown) => void): unknown =>
    new Proxy(
      {},
      {
        get(_target, name: string) {
          if (name === 'withSuccessHandler') return (cb: (value: unknown) => void) => makeRunner(cb, onFailure)
          if (name === 'withFailureHandler') return (cb: (error: unknown) => void) => makeRunner(onSuccess, cb)
          const fn = functions[name]
          if (!fn) return undefined
          return (...args: unknown[]) => {
            try {
              onSuccess?.(fn(...args))
            } catch (err) {
              onFailure?.(err)
            }
          }
        },
      },
    )
  ;(window as unknown as { google: unknown }).google = { script: { run: makeRunner() } }
}

afterEach(() => {
  delete (window as unknown as { google?: unknown }).google
})

describe('createHostBridge with Apps Script', () => {
  it('refuses an older Code.gs that still has rememberDraftRevision', async () => {
    // The release before host versions returned a revision recorded on connect.
    installRunner({ rememberDraftRevision: () => 4, readDocument: () => ({ elements: [] }) })
    const host = createHostBridge()
    await expect(host.rememberDraftRevision('doc-1', 'https://x/s/t', 4, false)).rejects.toThrow(
      'different releases',
    )
    await expect(host.readDocument()).rejects.toThrow('different releases')
  })

  it('refuses a Code.gs from a different release', async () => {
    installRunner({ hostVersion: () => HOST_VERSION + 1, getLinkedBriefUrl: () => null })
    await expect(createHostBridge().getLinkedBriefUrl()).rejects.toThrow('different releases')
  })

  it('refuses the Code.gs from before article tabs', async () => {
    // That release reads whichever tab is open, so it would score and sync a Brief tab.
    installRunner({ hostVersion: () => 2, readDocument: () => ({ docId: 'doc-1', elements: [], imageCount: 0 }) })
    await expect(createHostBridge().readDocument()).rejects.toThrow('different releases')
  })

  it('refuses a document read that does not say which tab it is', async () => {
    installRunner({
      hostVersion: () => HOST_VERSION,
      readDocument: () => ({ docId: 'doc-1', title: 'Doc', elements: [], imageCount: 0 }),
    })
    await expect(createHostBridge().readDocument()).rejects.toThrow('different releases')
  })

  it('calls through to a Code.gs from the same release', async () => {
    installRunner({ hostVersion: () => HOST_VERSION, getLinkedBriefUrl: () => 'https://x/s/t' })
    await expect(createHostBridge().getLinkedBriefUrl()).resolves.toBe('https://x/s/t')
  })
})
