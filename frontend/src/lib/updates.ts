// What to say of one of Google's search updates (decision 0171). The server decides what happened.
import { count, daysName } from './sites'
import type { SearchUpdate } from './types'

/** With its sign, and never “-0%”. */
export function percent(part: number): string {
  const n = Math.round(part * 100)
  return n === 0 ? 'no change' : `${n > 0 ? '+' : '−'}${count(Math.abs(n))}%`
}

export const between = ({ low, high }: { low: number; high: number }) => {
  const [a, b] = [percent(low), percent(high)].map((said) => (said === 'no change' ? '0%' : said))
  return `${a} to ${b}`
}

type Said = { text: string; why?: string; tone?: 'good' | 'over' }

const beside = (by: string) => (by === 'no change' ? 'Clicks didn’t change' : `Clicks ${by}`)

export function verdict(u: SearchUpdate): Said {
  const by = u.change === null ? '' : percent(u.change)
  switch (u.state) {
    case 'announced': return { text: 'No start date yet' }
    case 'running': return { text: 'Still rolling out' }
    case 'early': return { text: 'Too early to say', why: u.ready ? `Needs figures up to ${daysName(u.ready, u.ready)}` : undefined }
    case 'missing': return { text: 'Can’t say', why: 'There aren’t figures for all four weeks either side' }
    case 'few': return { text: 'Too little data', why: 'Too few clicks to compare' }
    case 'short': return { text: 'Too little data', why: `Clicks ${by}. Not enough history to say if that’s unusual` }
    case 'none': return { text: 'No clear change', why: by === 'no change' ? undefined : `Clicks ${by}${u.ordinary ? `. Ordinary here is ${between(u.ordinary)}` : ''}` }
    // Above or below what is ordinary here, which on a site that is growing or shrinking fast isn't the
    // same as more or fewer clicks than before.
    case 'up': return by.startsWith('+') ? { text: `Clicks up ${by.slice(1)}`, tone: 'good' } : { text: 'Better than usual', why: beside(by) }
    case 'down': return by.startsWith('−') ? { text: `Clicks down ${by.slice(1)}`, tone: 'over' } : { text: 'Worse than usual', why: beside(by) }
  }
}
