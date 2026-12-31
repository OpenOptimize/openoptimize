import type { ApiError } from '@/lib/api'
import { Blank } from '@/components/site/bits'
import { country, deviceName } from '@/lib/performance'
import { dayName, shortAddress } from '@/lib/sites'
import type { SharedTable } from '@/lib/types'

export const Notes = ({ notes }: { notes: string[] }) => (notes.length ? <p className="text-[12.5px] text-muted-foreground">{notes.join(' ')}</p> : null)

export const Failed = ({ error, reload }: { error: ApiError; reload: () => Promise<boolean> }) => (
  <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
)

/** What a row is of. A page's leads to the public page, and nothing else leads anywhere. */
export function RowName({ by, row, home }: { by: string; row: SharedTable['rows'][number]; home: string }) {
  const title = by === 'countries' ? country(row.title) : by === 'devices' ? deviceName(row.name) : by === 'dates' ? dayName(row.name, true) : by === 'pages' ? row.title || shortAddress(row.name, home) : row.name
  if (by !== 'pages') return <span className="font-medium wrap-anywhere">{title}</span>
  return <PageName title={title} address={row.name} home={home} />
}

export function PageName({ title, address, home }: { title: string; address: string; home: string }) {
  const short = shortAddress(address, home)
  return (
    <a href={address} target="_blank" rel="noreferrer" title={address} className="group block min-w-0">
      <span className="block truncate font-medium group-hover:underline">{title || short}</span>
      {title && short !== title && <span className="block truncate text-[12.5px] text-muted-foreground">{short}</span>}
    </a>
  )
}
