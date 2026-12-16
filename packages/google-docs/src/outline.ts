import type { Brief } from '@openoptimize/scorer'

export type Heading = { level: 2 | 3; text: string }
export type OutlinePage = { rank: number; domain: string; url: string; title: string; headings: Heading[] }
export type Outline = {
  searched: string[]
  asked: string[]
  pages: OutlinePage[]
  kept: boolean
}

const same = (text: string) => text.trim().toLowerCase().replace(/\s+/g, ' ')

export function outlineOf(brief: Brief): Outline {
  const read = brief.competitors.filter((c) => !c.excluded)
  const pages = read.map((c) => ({
    rank: c.rank,
    domain: c.domain,
    url: c.url,
    title: c.title,
    headings: c.headings ?? [],
  }))
  const seen = new Set(brief.questions.map(same))
  const asked: string[] = []
  for (const h of pages.flatMap((p) => p.headings)) {
    const key = same(h.text)
    if (!key.endsWith('?') || seen.has(key)) continue
    seen.add(key)
    asked.push(h.text.trim())
  }
  return {
    searched: brief.questions,
    asked,
    pages,
    kept: read.some((c) => c.headings !== undefined),
  }
}
