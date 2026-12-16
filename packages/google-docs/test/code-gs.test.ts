import { readFileSync } from 'node:fs'
import path from 'node:path'
import { createContext, runInContext } from 'node:vm'
import { describe, expect, it } from 'vitest'
import { HOST_VERSION } from '../src/host'

type RememberDraftRevision = (docId: string, url: string, revision: number, afterSave: boolean) => number | null

// Runs the real Code.gs against small stand-ins for the Apps Script services it uses.
function loadCodeGs(docId = 'doc-1') {
  const properties = new Map<string, string>()
  const context = createContext({
    DocumentApp: { getActiveDocument: () => ({ getId: () => docId }) },
    PropertiesService: {
      getUserProperties: () => ({
        getProperty: (key: string) => properties.get(key) ?? null,
        setProperty: (key: string, value: string) => void properties.set(key, value),
      }),
    },
    LockService: { getUserLock: () => ({ waitLock: () => undefined, releaseLock: () => undefined }) },
    Utilities: {
      DigestAlgorithm: { SHA_256: 'sha256' },
      computeDigest: (_algorithm: string, value: string) => Array.from(Buffer.from(value)),
      base64EncodeWebSafe: (bytes: number[]) => Buffer.from(bytes).toString('base64url'),
    },
  })
  runInContext(readFileSync(path.join(import.meta.dirname, '../appsscript/Code.gs'), 'utf8'), context)
  return {
    remember: context.rememberDraftRevision as RememberDraftRevision,
    hostVersion: context.hostVersion as (() => number) | undefined,
    properties,
  }
}

describe('Code.gs rememberDraftRevision', () => {
  const url = 'https://briefs.example.com/s/token'

  it('acknowledges nothing for a Doc that has never synced with the link', () => {
    const { remember, properties } = loadCodeGs()
    expect(remember('doc-1', url, 4, false)).toBeNull()
    expect(properties.size).toBe(0)
  })

  it('records a save and keeps the highest revision saved', () => {
    const { remember } = loadCodeGs()
    expect(remember('doc-1', url, 4, true)).toBe(4)
    expect(remember('doc-1', url, 6, false)).toBe(4)
    expect(remember('doc-1', url, 3, true)).toBe(4)
    expect(remember('doc-1', url, 5, true)).toBe(5)
  })

  it('does not trust a revision an older release recorded on connect', () => {
    // Releases before host version 2 stored the brief's revision on connect, not only on save.
    const { remember, properties } = loadCodeGs()
    const digest = Buffer.from(url).toString('base64url')
    properties.set(`oo.revision.doc-1.${digest}`, '4')
    expect(remember('doc-1', url, 4, false)).toBeNull()
  })

  it('refuses when the active Doc is a different one', () => {
    const { remember } = loadCodeGs('doc-2')
    expect(() => remember('doc-1', url, 1, true)).toThrow('The active Google Doc changed.')
  })
})

describe('Code.gs hostVersion', () => {
  it('matches the sidebar it ships with', () => {
    expect(loadCodeGs().hostVersion?.()).toBe(HOST_VERSION)
  })
})
