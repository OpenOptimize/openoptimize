// How the lists of Google's figures are named and laid out, in the app and in what is shared from it.
import { countryName } from './keywords'
import type { Measure } from './sites'
import type { PerformanceList } from './types'

export const LISTS: Record<PerformanceList, { many: string; one: string }> = {
  queries: { many: 'Queries', one: 'Query' }, pages: { many: 'Pages', one: 'Page' }, countries: { many: 'Countries', one: 'Country' },
  devices: { many: 'Devices', one: 'Device' }, dates: { many: 'Dates', one: 'Date' },
}
export const WIDTHS: Record<Measure, number> = { clicks: 88, impressions: 116, ctr: 84, position: 96 }
export const DEVICES: [string, string][] = [['desktop', 'Desktop'], ['mobile', 'Mobile'], ['tablet', 'Tablet']]
export const deviceName = (id: string) => DEVICES.find(([d]) => d === id)?.[1] ?? id
export const country = (short: string) => (short.length === 2 ? countryName(short) : 'Unknown')
