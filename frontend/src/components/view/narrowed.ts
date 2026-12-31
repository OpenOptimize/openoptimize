import { country, deviceName } from '@/lib/performance'
import { TYPES } from '@/lib/sites'
import type { LinkShows, SharedView } from '@/lib/types'

/** What is left out arrives without its text. */
export const onlySaid = ({ on, operator, value }: LinkShows['only'][number]) => !value ? `Some ${on === 'query' ? 'queries' : 'URLs'} left out` : `${on === 'query' ? 'Queries' : 'URLs'} ${operator === 'contains' ? 'with' : 'without'} “${value}”`

/** The same without the text, which can name the site. */
const onlyHidden = ({ on, operator }: LinkShows['only'][number]) => `Some ${on === 'query' ? 'queries' : 'URLs'} ${operator === 'contains' ? 'only' : 'left out'}`

/** What the figures are of, where that isn't the whole site. */
export const narrowedTo = ({ type, country: code, device, only }: Pick<SharedView, 'type' | 'country' | 'device' | 'only'>, hide = false): string[] =>
  [...(type === 'web' ? [] : [TYPES[type].name]), ...(code ? [country(code)] : []), ...(device ? [deviceName(device)] : []), ...new Set(only.map(hide ? onlyHidden : onlySaid))]
