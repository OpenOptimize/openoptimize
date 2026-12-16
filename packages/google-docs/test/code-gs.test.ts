import { readFileSync } from 'node:fs'
import path from 'node:path'
import { createContext, runInContext } from 'node:vm'
import { describe, expect, it } from 'vitest'
import { HOST_VERSION, NO_ARTICLE_TAB } from '../src/host'

type RememberDraftRevision = (docId: string, url: string, revision: number, afterSave: boolean) => number | null

const ElementType = { BODY_SECTION: 'BODY_SECTION', PARAGRAPH: 'PARAGRAPH', TEXT: 'TEXT' }
const ParagraphHeading = { NORMAL: 'NORMAL', TITLE: 'TITLE', HEADING1: 'H1', HEADING2: 'H2', HEADING3: 'H3' }

type FakeParagraph = { text: string; heading: string }

/** A tab's body holding plain paragraphs, shaped as DocumentApp returns them. */
function fakeBody(paragraphs: FakeParagraph[]) {
  const body = {
    paragraphs,
    getType: () => ElementType.BODY_SECTION,
    getNumChildren: () => paragraphs.length,
    getChildIndex: (el: { index: number }) => el.index,
    getChild: (index: number) => paragraphElement(body, index),
    insertParagraph: (index: number, text: string) => {
      paragraphs.splice(index, 0, { text, heading: ParagraphHeading.NORMAL })
      return headingSetter(paragraphs[index]!)
    },
    appendParagraph: (text: string) => {
      paragraphs.push({ text, heading: ParagraphHeading.NORMAL })
      return headingSetter(paragraphs[paragraphs.length - 1]!)
    },
  }
  return body
}

function headingSetter(p: FakeParagraph) {
  return { setHeading: (heading: string) => void (p.heading = heading) }
}

function paragraphElement(body: ReturnType<typeof fakeBody>, index: number) {
  const p = body.paragraphs[index]!
  const text = {
    getType: () => ElementType.TEXT,
    asText: () => text,
    getText: () => p.text,
    getTextAttributeIndices: () => [0],
    isBold: () => false,
    isItalic: () => false,
    isStrikethrough: () => false,
    getLinkUrl: () => null,
  }
  const el = {
    index,
    getType: () => ElementType.PARAGRAPH,
    getParent: () => body,
    asParagraph: () => el,
    getHeading: () => p.heading,
    getPositionedImages: () => [],
    getNumChildren: () => 1,
    getChild: () => text,
  }
  return el
}

type FakeTab = { id: string; title: string; paragraphs: FakeParagraph[]; children?: FakeTab[] }

/** A Doc with tabs. Like DocumentApp, getBody() and getCursor() follow the tab that is open. */
function fakeDoc(tabs: FakeTab[], activeId: string, cursorIndex: number | null = null) {
  const bodies = new Map<string, ReturnType<typeof fakeBody>>()
  const all: FakeTab[] = []
  const walk = (list: FakeTab[]) => list.forEach((t) => (all.push(t), walk(t.children ?? [])))
  walk(tabs)
  for (const t of all) bodies.set(t.id, fakeBody(t.paragraphs))
  const tabObject = (t: FakeTab): unknown => ({
    getId: () => t.id,
    getTitle: () => t.title,
    getChildTabs: () => (t.children ?? []).map(tabObject),
    asDocumentTab: () => ({ getBody: () => bodies.get(t.id) }),
  })
  return {
    getId: () => 'doc-1',
    getName: () => 'How to make sourdough starter',
    getTabs: () => tabs.map(tabObject),
    getActiveTab: () => tabObject(all.find((t) => t.id === activeId)!),
    getBody: () => bodies.get(activeId),
    getCursor: () =>
      cursorIndex === null ? null : { getElement: () => paragraphElement(bodies.get(activeId)!, cursorIndex) },
  }
}

// Runs the real Code.gs against small stand-ins for the Apps Script services it uses.
function loadCodeGs(docId = 'doc-1', doc: unknown = { getId: () => docId }) {
  const properties = new Map<string, string>()
  const context = createContext({
    DocumentApp: { getActiveDocument: () => doc, ElementType, ParagraphHeading },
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
    read: context.readDocument as () => { elements: Array<{ runs: Array<{ text: string }> }>; articleTab: string | null },
    insertHeading: context.insertHeading as (level: number, text: string) => void,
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

describe('Code.gs with tabs', () => {
  const para = (text: string): FakeParagraph => ({ text, heading: ParagraphHeading.NORMAL })
  const texts = (snap: { elements: Array<{ runs: Array<{ text: string }> }> }) =>
    snap.elements.map((e) => e.runs.map((r) => r.text).join(''))

  it('reads the article tab whichever tab is open, and never a tab named Brief', () => {
    const tabs: FakeTab[] = [
      { id: 'brief', title: 'Brief', paragraphs: [para('Audience: home bakers')], children: [
        { id: 'notes', title: 'Notes', paragraphs: [para('Call the client')] },
      ] },
      { id: 'article', title: 'Article', paragraphs: [para('Feed the starter daily.')] },
      { id: 'old', title: 'Old draft', paragraphs: [para('An earlier attempt')] },
    ]
    for (const open of ['brief', 'notes', 'article', 'old']) {
      const snap = loadCodeGs('doc-1', fakeDoc(tabs, open)).read()
      expect(texts(snap), open).toEqual(['Feed the starter daily.'])
      expect(snap.articleTab).toBe('Article')
    }
  })

  it('skips a Brief tab whatever its case or spacing', () => {
    const doc = fakeDoc(
      [
        { id: 'b', title: '  BRIEF ', paragraphs: [para('Tone: friendly')] },
        { id: 'a', title: 'Draft', paragraphs: [para('Flour and water.')] },
      ],
      'b',
    )
    expect(texts(loadCodeGs('doc-1', doc).read())).toEqual(['Flour and water.'])
  })

  it('refuses to read a Doc whose only tab is the Brief', () => {
    const doc = fakeDoc([{ id: 'b', title: 'Brief', paragraphs: [para('Tone: friendly')] }], 'b')
    expect(() => loadCodeGs('doc-1', doc).read()).toThrow('has no tab to score')
  })

  it('refuses to read a Doc when it cannot tell which tab is which', () => {
    const { getTabs: _omitted, ...doc } = fakeDoc([{ id: 't', title: 'Brief', paragraphs: [para('Tone')] }], 't')
    expect(() => loadCodeGs('doc-1', doc).read()).toThrow()
  })

  it('says the same thing as the sidebar when only a Brief tab is left', () => {
    const doc = fakeDoc([{ id: 'b', title: 'Brief', paragraphs: [para('Tone: friendly')] }], 'b')
    expect(() => loadCodeGs('doc-1', doc).read()).toThrow(NO_ARTICLE_TAB)
  })

  it('reads a Doc with one tab as before', () => {
    const doc = fakeDoc([{ id: 't', title: 'Tab 1', paragraphs: [para('Only text.')] }], 't')
    const snap = loadCodeGs('doc-1', doc).read()
    expect(texts(snap)).toEqual(['Only text.'])
    expect(snap.articleTab).toBeNull()
  })

  it('inserts a heading in the article tab, at the cursor only when the article tab is open', () => {
    const brief: FakeTab = { id: 'brief', title: 'Brief', paragraphs: [para('Audience'), para('Tone')] }
    const article: FakeTab = { id: 'article', title: 'Article', paragraphs: [para('Intro'), para('Body')] }
    loadCodeGs('doc-1', fakeDoc([brief, article], 'brief', 0)).insertHeading(2, 'Feeding')
    expect(brief.paragraphs.map((p) => p.text)).toEqual(['Audience', 'Tone'])
    expect(article.paragraphs.map((p) => p.text)).toEqual(['Intro', 'Body', 'Feeding'])

    loadCodeGs('doc-1', fakeDoc([brief, article], 'article', 0)).insertHeading(3, 'Flour')
    expect(article.paragraphs.map((p) => [p.text, p.heading])).toEqual([
      ['Intro', 'NORMAL'],
      ['Flour', 'H3'],
      ['Body', 'NORMAL'],
      ['Feeding', 'H2'],
    ])
  })
})

describe('Code.gs hostVersion', () => {
  it('matches the sidebar it ships with', () => {
    expect(loadCodeGs().hostVersion?.()).toBe(HOST_VERSION)
  })
})
