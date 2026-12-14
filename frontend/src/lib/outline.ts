import type { Brief } from '@openoptimize/scorer'

export type Heading = { level: 2 | 3; text: string }
export type OutlinePage = { rank: number; domain: string; url: string; title: string; headings: Heading[] }
export type Outline = {
  /** Questions the search results list, as the search gave them. */
  searched: string[]
  /** Headings on the ranking pages that are worded as a question, each once. */
  asked: string[]
  pages: OutlinePage[]
  /** False for a brief built before headings were kept. */
  kept: boolean
}

const same = (text: string) => text.trim().toLowerCase().replace(/\s+/g, ' ')

/** What the outline view shows, from the brief alone. Evidence for a writer: none of it is scored. */
export function outlineOf(brief: Brief): Outline {
  const read = brief.competitors.filter((c) => !c.excluded)
  const pages = read.map((c) => ({ rank: c.rank, domain: c.domain, url: c.url, title: c.title, headings: c.headings ?? [] }))
  const seen = new Set(brief.questions.map(same))
  const asked: string[] = []
  for (const h of pages.flatMap((p) => p.headings)) {
    const key = same(h.text)
    if (!key.endsWith('?') || seen.has(key)) continue
    seen.add(key)
    asked.push(h.text.trim())
  }
  return { searched: brief.questions, asked, pages, kept: read.some((c) => c.headings !== undefined) }
}
