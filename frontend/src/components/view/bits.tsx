import type { ApiError } from '@/lib/api'
import { Blank } from '@/components/site/bits'

export const Notes = ({ notes }: { notes: string[] }) => (notes.length ? <p className="text-[12.5px] text-muted-foreground">{notes.join(' ')}</p> : null)

export const Failed = ({ error, reload }: { error: ApiError; reload: () => Promise<boolean> }) => (
  <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
)
