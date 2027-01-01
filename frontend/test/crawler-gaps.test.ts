import { expect, it } from 'vitest'
import { gaps } from '../src/lib/crawlers'
import type { CrawlerDates } from '../src/lib/types'

const DATES: CrawlerDates = {
  range: '28', compare: 'previous', spans: {}, first: '2026-09-01', last: '2026-11-30', newest: '2026-11-30', empty: [],
  period: { start: '2026-11-03', end: '2026-11-30' }, before: { start: '2026-10-06', end: '2026-11-02' },
}

it('says nothing when every day has something', () => {
  expect(gaps(DATES)).toBe('')
})

it('says when a new log starts', () => {
  for (const compare of ['', 'previous', 'none']) expect(gaps({ ...DATES, first: '2026-11-26', before: null, compare })).toBe('The log starts on 26 Nov 2026.')
})

it('says why nothing is compared, and only what is true', () => {
  // It began part way through the dates before, so something did come in on them.
  expect(gaps({ ...DATES, first: '2026-10-20', before: null, compare: '' })).toBe('The log doesn’t go back far enough to compare.')
  expect(gaps({ ...DATES, before: null })).toBe('Nothing came in on the dates before, so there is nothing to compare with.')
  expect(gaps({ ...DATES, before: null, compare: 'none' })).toBe('')
  // These dates have nothing, so the ones before aren't the reason.
  const period = { start: '2026-11-28', end: '2026-11-30' }
  expect(gaps({ ...DATES, period, before: null, empty: ['2026-11-28', '2026-11-29', '2026-11-30'], newest: '2026-11-27' })).toBe('Nothing came in on 3 days of these dates. The last to come in was for 27 Nov 2026.')
})

it('counts the days before a log starts as missing from the dates compared with', () => {
  expect(gaps({ ...DATES, first: '2026-10-09', empty: ['2026-10-20'] })).toBe('Nothing came in on 4 days of the dates before.')
})

it('says when a log stopped, and not when it has started again today', () => {
  const empty = ['2026-11-27', '2026-11-28', '2026-11-29', '2026-11-30']
  expect(gaps({ ...DATES, empty, newest: '2026-11-26' })).toBe('Nothing came in on 4 days of these dates. The last to come in was for 26 Nov 2026.')
  expect(gaps({ ...DATES, empty, newest: '2026-12-01' })).toBe('Nothing came in on 4 days of these dates.')
  // One day can be a log that is sent in the morning.
  expect(gaps({ ...DATES, empty: ['2026-11-30'], newest: '2026-11-29' })).toBe('Nothing came in on 1 day of these dates.')
})
