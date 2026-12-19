import type { Brief, Weights } from '@openoptimize/scorer'

export type DocRun = {
  text: string
  bold?: boolean
  italic?: boolean
  strike?: boolean
  link?: string
}

export type DocTableCell = {
  paragraphs: DocRun[][]
  images?: number
}

export type DocTableRow = {
  cells: DocTableCell[]
}

export type DocElement =
  | {
      kind: 'paragraph'
      heading: 0 | 1 | 2 | 3 | 4 | 5 | 6
      runs: DocRun[]
      images?: number
    }
  | {
      kind: 'listItem'
      ordered: boolean
      nesting: number
      runs: DocRun[]
      images?: number
    }
  | {
      kind: 'table'
      rows: DocTableRow[]
    }
  | {
      kind: 'hr'
    }

export type DocSnapshot = {
  docId: string
  title: string
  // The tab scored, named only when the Doc has other tabs. Code.gs never reads a "Brief" tab.
  articleTab?: string | null
  elements: DocElement[]
  imageCount: number
}

export type TiptapMark =
  | { type: 'bold' }
  | { type: 'italic' }
  | { type: 'strike' }
  | { type: 'link'; attrs: { href: string } }

export type TiptapNode = {
  type: string
  text?: string
  attrs?: { level?: number; [key: string]: unknown } | null
  marks?: TiptapMark[]
  content?: TiptapNode[]
}

export type DraftSnapshot = {
  doc: TiptapNode
  // Missing from installs older than the SEO title and description checks.
  seo_title?: string
  description?: string
  revision: number
  score: number | null
  words: number
  scorer: string
  updated: string
}

export type SharedBriefResponse = {
  keyword: string
  country: string
  status: string
  target: number
  can_edit: boolean
  label: string
  data: Brief | null
  draft: DraftSnapshot
  // Missing from installs older than the writer's brief.
  writer_brief?: { doc: TiptapNode | null; revision: number }
  max_upload_bytes: number
}

export type SavedDraftResponse = {
  revision: number
  score: number | null
  // The split the score was made with. Missing from installs older than the score split setting.
  weights?: Weights | null
  words: number
  scorer: string
  updated: string
}

export type HostBridge = {
  isAppsScript: boolean
  readDocument: () => Promise<DocSnapshot>
  insertHeading: (level: 2 | 3, text: string) => Promise<void>
  getLinkedBriefUrl: () => Promise<string | null>
  setLinkedBriefUrl: (url: string) => Promise<void>
  clearLinkedBriefUrl: () => Promise<void>
  /** The revision this Doc last synced with this link, or null if it never has. */
  rememberDraftRevision: (docId: string, url: string, revision: number, afterSave: boolean) => Promise<number | null>
}
