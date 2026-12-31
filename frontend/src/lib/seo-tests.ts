// What to say of an SEO test (decision 0173). The server works it out.
import { count, daysName, plural } from './sites'
import type { SeoTest, SeoTestResult } from './types'
import { between, percent } from './updates'

export const LENGTHS = [2, 4, 6, 8]
export const LENGTH = 4

type Said = { text: string; why?: string; tone?: 'good' | 'over' }

/** Before the result is loaded, or for someone who may not see it. */
export const standing = (test: SeoTest): string => (test.over ? 'Finished' : `Needs figures up to ${daysName(test.ready, test.ready)}`)

export function verdict(r: SeoTestResult, test: SeoTest): Said {
  switch (r.state) {
    case 'early': return { text: 'Too early to say', why: `Needs figures up to ${daysName(test.ready, test.ready)}` }
    case 'gone': return { text: 'Can’t say', why: 'The pages are no longer on this site' }
    case 'missing': return { text: 'Can’t say', why: 'There aren’t Search Console figures for every day compared' }
    case 'few': return { text: 'Too little data', why: 'Fewer than 100 clicks before and after' }
    case 'alone': return { text: 'Too little data', why: 'Fewer than 5 similar pages stayed the same' }
    case 'short': return { text: 'Too little data', why: tooFew(r, test) }
    case 'none': return { text: 'No clear effect', why: `Somewhere from ${range(r)}` }
    // Set against similar pages, so it can be more or fewer than the clicks alone say.
    case 'up': return { text: `${range(r)} clicks`, why: 'More than similar pages', tone: 'good' }
    case 'down': return { text: `${range(r)} clicks`, why: 'Fewer than similar pages', tone: 'over' }
  }
}

function tooFew(r: SeoTestResult, test: SeoTest): string {
  const least = Math.max(3 * test.weeks, 6)
  return r.weeks < least ? `Only ${plural(r.weeks, 'week')} of figures for ${test.pages.length === 1 ? 'this page' : 'all these pages'} before it. It takes ${count(least)}` : 'Too few of the weeks before it can be compared'
}

/** An end that is nearly nothing keeps a decimal, as 0% in the range means no clear effect. */
export function range(r: SeoTestResult): string {
  const [low, high] = [r.low ?? 0, r.high ?? 0]
  const near = Math.min(Math.abs(low), Math.abs(high))
  if (low * high <= 0 || near >= 0.005) return between({ low, high })
  const tenth = `${Math.max(0.1, near * 100).toFixed(1)}%`
  return low > 0 ? `+${tenth} to ${percent(high)}` : `${percent(low)} to −${tenth}`
}

/** How the tested pages' own clicks moved, or nothing when there were none before. */
export function moved(r: SeoTestResult): string {
  if (!r.now || !r.was || !r.was.clicks) return ''
  return percent(r.now.clicks / r.was.clicks - 1)
}
