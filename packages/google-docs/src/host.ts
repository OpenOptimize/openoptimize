import type { DocElement, DocSnapshot, HostBridge } from './types'

type Runner = {
  withSuccessHandler: <T>(cb: (value: T) => void) => Runner
  withFailureHandler: (cb: (error: unknown) => void) => Runner
}

declare global {
  interface Window {
    google?: {
      script?: {
        run?: Runner
      }
    }
  }
}

/**
 * The contract between this sidebar and Code.gs. Bump it, and Code.gs's hostVersion(), together
 * whenever either side changes what it sends or expects. An older Code.gs can still have every
 * function the sidebar calls and return answers the sidebar would misread.
 */
export const HOST_VERSION = 3

/** What Code.gs throws when every tab is a Brief tab. It must match readDocument() there. */
export const NO_ARTICLE_TAB = 'This Doc has no tab to score besides "Brief". Add a tab for the article.'

const MISMATCH =
  'This sidebar and Code.gs come from different releases. Replace Code.gs, appsscript.json and sidebar.html together.'

function callAppsScript<T>(name: string, ...args: unknown[]): Promise<T> {
  return new Promise((resolve, reject) => {
    const runner = window.google?.script?.run
    if (!runner) {
      reject(new Error('Google Apps Script runtime is unavailable.'))
      return
    }
    const call = runner
      .withSuccessHandler<T>((value) => resolve(value))
      .withFailureHandler((err) => {
        const message = err instanceof Error ? err.message : String(err ?? 'Apps Script error')
        reject(new Error(message))
      })
    const fn = (call as unknown as Record<string, ((...fnArgs: unknown[]) => void) | undefined>)[name]
    if (typeof fn !== 'function') {
      reject(new Error(MISMATCH))
      return
    }
    fn(...args)
  })
}

const PREVIEW_LINK_KEY = 'oo.gdocs.preview.link'
const PREVIEW_DOC_KEY = 'oo.gdocs.preview.text'

const DEFAULT_PREVIEW_TEXT = `# How to make a sourdough starter at home

A lively sourdough starter needs only flour, water and patience. Within a week of daily feedings, wild yeast and lactic acid bacteria turn a simple paste into a reliable leaven.

## Choosing flour and water

Unbleached bread flour or stoneground whole rye gives wild yeast plenty of minerals to feed on. Filtered or rested tap water works best when chlorine levels are high.

- Equal parts flour and water by weight on day one
- Keep the jar in a warm spot around 24°C
- Discard half before each daily feeding

## Daily feeding schedule

By day four you should see steady bubbles and a clean, tangy aroma. Once the starter doubles within four hours of feeding, it is ready for baking.`

/** Convert plain markdown-like preview text into a DocSnapshot for local browser development. */
export function previewTextToSnapshot(text: string): DocSnapshot {
  const lines = text.split(/\r?\n/)
  const elements: DocElement[] = []
  let title = 'Untitled document'

  for (const line of lines) {
    const headingMatch = /^(#{1,6})\s+(.*)$/.exec(line)
    if (headingMatch) {
      const level = headingMatch[1]!.length as 1 | 2 | 3 | 4 | 5 | 6
      const textPart = headingMatch[2] ?? ''
      if (level === 1 && title === 'Untitled document' && textPart.trim()) {
        title = textPart.trim()
      }
      elements.push({ kind: 'paragraph', heading: level, runs: [{ text: textPart }], images: 0 })
      continue
    }
    const bulletMatch = /^-\s+(.*)$/.exec(line)
    if (bulletMatch) {
      elements.push({
        kind: 'listItem',
        ordered: false,
        nesting: 0,
        runs: [{ text: bulletMatch[1] ?? '' }],
        images: 0,
      })
      continue
    }
    if (line.trim() === '---') {
      elements.push({ kind: 'hr' })
      continue
    }
    if (line.trim()) {
      elements.push({ kind: 'paragraph', heading: 0, runs: [{ text: line }], images: 0 })
    }
  }

  return { docId: 'preview-doc', title, elements, imageCount: 0 }
}

export function getPreviewText(): string {
  return window.localStorage.getItem(PREVIEW_DOC_KEY) ?? DEFAULT_PREVIEW_TEXT
}

export const PREVIEW_CHANGE_EVENT = 'oo-preview-change'

export function setPreviewText(text: string): void {
  window.localStorage.setItem(PREVIEW_DOC_KEY, text)
  window.dispatchEvent(new Event(PREVIEW_CHANGE_EVENT))
}

function createAppsScriptBridge(): HostBridge {
  // Checked once per sidebar; a failed check is retried, since it may only have been the network.
  let compatible: Promise<void> | null = null
  const ensureCompatible = () => {
    compatible ??= callAppsScript<number>('hostVersion').then((version) => {
      if (version !== HOST_VERSION) throw new Error(MISMATCH)
    })
    compatible.catch(() => {
      compatible = null
    })
    return compatible
  }
  const call = async <T>(name: string, ...args: unknown[]): Promise<T> => {
    await ensureCompatible()
    return callAppsScript<T>(name, ...args)
  }

  return {
    isAppsScript: true,
    readDocument: async () => {
      const snap = await call<DocSnapshot>('readDocument')
      // A read that cannot say which tab it came from may be the Brief tab: never score or sync it.
      if (snap?.articleTab === undefined) throw new Error(MISMATCH)
      return snap
    },
    insertHeading: (level, text) => call<void>('insertHeading', level, text),
    getLinkedBriefUrl: () => call<string | null>('getLinkedBriefUrl'),
    setLinkedBriefUrl: (url) => call<void>('setLinkedBriefUrl', url),
    clearLinkedBriefUrl: () => call<void>('clearLinkedBriefUrl'),
    rememberDraftRevision: (docId, url, revision, afterSave) =>
      call<number | null>('rememberDraftRevision', docId, url, revision, afterSave),
  }
}

export function createHostBridge(): HostBridge {
  if (window.google?.script?.run) return createAppsScriptBridge()

  return {
    isAppsScript: false,
    readDocument: async () => previewTextToSnapshot(getPreviewText()),
    insertHeading: async (level, text) => {
      const prefix = '#'.repeat(level)
      const current = getPreviewText().trimEnd()
      setPreviewText(`${current}\n\n${prefix} ${text.trim()}\n`)
    },
    getLinkedBriefUrl: async () => window.localStorage.getItem(PREVIEW_LINK_KEY),
    setLinkedBriefUrl: async (url) => {
      window.localStorage.setItem(PREVIEW_LINK_KEY, url)
    },
    clearLinkedBriefUrl: async () => {
      window.localStorage.removeItem(PREVIEW_LINK_KEY)
    },
    rememberDraftRevision: async (docId, url, revision, afterSave) => {
      const key = `oo.gdocs.preview.revision.${docId}.${url}`
      const stored = window.localStorage.getItem(key)
      if (afterSave && (stored === null || revision > Number(stored))) {
        window.localStorage.setItem(key, String(revision))
        return revision
      }
      return stored === null ? null : Number(stored)
    },
  }
}
