// Following searches: choosing them, stopping, and where one of them came on each day. See decision 0157.
import { useState } from 'react'
import { Check, Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import type { ChartPoint } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'
import { LineChart } from './LineChart'
import { field, Opens } from './ReportTools'

type Wanted = { searches: string[]; page?: string | null; address?: string; followed: boolean }

function useDecide(site: string, done: () => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const decide = async (wanted: Wanted) => {
    setBusy(true)
    setError('')
    try {
      await api.put(`/sites/${site}/followed`, wanted)
      setBusy(false)
      done()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return { busy, error, decide }
}

/** Follows a search for the whole site, or stops. */
export function Follow({ site, search }: { site: string; search: string }) {
  const { data, error: failed, fresh, reload } = useLoad(() => api.get<{ followed: boolean }>(`/sites/${site}/followed?${new URLSearchParams({ search })}`), [site, search])
  const { busy, error, decide } = useDecide(site, () => void reload())
  if (failed) return <Notice tone="over">{failed.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>
  if (!data || !fresh) return <div className="h-8 max-sm:h-10" />
  return (
    <div className="space-y-2">
      <button className="btn max-sm:h-10!" aria-pressed={data.followed} disabled={busy} title={data.followed ? 'Stop following it in Rank tracking' : 'See where you come for it each day in Rank tracking'} onClick={() => void decide({ searches: [search], followed: !data.followed })}>
        {data.followed ? <Check aria-hidden className="size-3.5" /> : <Plus aria-hidden className="size-3.5" />}{data.followed ? 'Following' : 'Follow'}
      </button>
      {error && <Notice tone="over">{error}</Notice>}
    </div>
  )
}

export function StopFollowing({ site, search, page, done }: { site: string; search: string; page: string | null; done: () => void }) {
  const { busy, error, decide } = useDecide(site, done)
  return (
    <div className="space-y-2">
      <button className="btn max-sm:h-10!" disabled={busy} onClick={() => void decide({ searches: [search], page, followed: false })}>Stop following</button>
      {error && <Notice tone="over">{error}</Notice>}
    </div>
  )
}

export function FollowSearches({ site, done }: { site: string; done: () => void }) {
  return <Opens label="Follow searches" icon={<Plus aria-hidden className="size-3.5" />}>{(close) => <Form site={site} done={() => { close(); done() }} />}</Opens>
}

function Form({ site, done }: { site: string; done: () => void }) {
  const [text, setText] = useState('')
  const [address, setAddress] = useState('')
  const { busy, error, decide } = useDecide(site, done)
  const searches = text.split('\n').map((s) => s.trim()).filter(Boolean)
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (searches.length && !busy) void decide({ searches, address, followed: true }) }}>
      <label className="grid gap-1.5"><span className="font-medium">Searches, one on each line</span><textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} autoFocus disabled={busy} className={`${field} h-auto! py-1.5`} /></label>
      <label className="grid gap-1.5"><span className="font-medium">Only for this page (optional)</span><input value={address} onChange={(e) => setAddress(e.target.value)} disabled={busy} inputMode="url" placeholder="https://example.com/guide" className={field} /></label>
      {error && <Notice tone="over">{error}</Notice>}
      <div className="flex justify-end"><button className={primary} disabled={busy || !searches.length}>Follow</button></div>
    </form>
  )
}

/** The average position on each day, with a gap on those it wasn't seen on. */
export function EachDay({ site, search, page, range }: { site: string; search: string; page: string | null; range: string }) {
  const asked = new URLSearchParams({ search, range, ...(page && { page }) }).toString()
  const { data, error, fresh, reload } = useLoad(() => api.get<ChartPoint[]>(`/sites/${site}/followed/days?${asked}`), [site, asked])
  return (
    <section>
      <h3 className="mb-2 font-medium">Position each day{page && ', for this page'}</h3>
      {error ? <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>
        : !data || !fresh ? <p aria-busy className="h-[190px] text-muted-foreground">Loading…</p>
          : data.some((p) => p.now && p.now.position !== null) ? <LineChart points={data} of="position" height={170} />
            : <p className="text-muted-foreground">{data.some((p) => p.now) ? 'It wasn’t seen on any of these days.' : 'None of these days has come in yet.'}</p>}
    </section>
  )
}
