import { country, deviceName } from '@/lib/performance'
import { TYPES } from '@/lib/sites'
import type { LinkShows, SharedView } from '@/lib/types'

/** What is left out arrives without its text. */
export const onlySaid = ({ on, operator, value }: LinkShows['only'][number]) => !value ? `Some ${on === 'query' ? 'queries' : 'URLs'} left out` : `${on === 'query' ? 'Queries' : 'URLs'} ${operator === 'contains' ? 'with' : 'without'} “${value}”`

/** What the figures are of, where that isn't the whole site. */
export const narrowedTo = ({ type, country: code, device, only }: Pick<SharedView, 'type' | 'country' | 'device' | 'only'>): string[] =>
  [...(type === 'web' ? [] : [TYPES[type].name]), ...(code ? [country(code)] : []), ...(device ? [deviceName(device)] : []), ...only.map(onlySaid)]
