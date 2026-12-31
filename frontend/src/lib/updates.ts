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

export function verdict(u: SearchUpdate): Said {
  const by = u.change === null ? '' : percent(u.change)
  switch (u.state) {
    case 'announced': return { text: 'Not started yet' }
    case 'running': return { text: 'Still rolling out' }
    case 'early': return { text: 'Too early to say', why: u.ready ? `Needs figures up to ${daysName(u.ready, u.ready)}` : undefined }
    case 'missing': return { text: 'Can’t say', why: 'Some days have no figures' }
    case 'few': return { text: 'Too little data', why: 'Too few clicks to compare' }
    case 'short': return { text: 'Too little data', why: `Clicks ${by}. Not enough history to say if that’s unusual` }
    case 'none': return { text: 'No clear change', why: by === 'no change' ? undefined : `Clicks ${by}, which is ordinary here` }
    case 'up': return { text: `Clicks up ${by.slice(1)}`, tone: 'good' }
    case 'down': return { text: `Clicks down ${by.slice(1)}`, tone: 'over' }
  }
}
