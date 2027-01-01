// Pages that moved: which old addresses are one page with a new one, saying so, and undoing it
// (decision 0174).
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { googleToday } from '@/lib/marks'
import { AT_ONCE, pairsOf } from '@/lib/moves'
import { useCan } from '@/lib/session'
import { daysName, plural, shortAddress } from '@/lib/sites'
import type { Joined, Move, MoveList, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Blank, Foot, primary } from './bits'
import { PageLink } from './Marks'
import { field } from './NoteDialog'

type Props = { site: Site; to: string | null; page: number; change: (next: Record<string, string | undefined>) => void; reload: () => void }

export function MovedPages({ site, to, page, change, reload }: Props) {
  const can = useCan()
  const [joining, setJoining] = useState(to !== null)
  const { data, error, fresh, reload: again } = useLoad(() => api.get<MoveList>(`/sites/${site.id}/moves?${new URLSearchParams({ page: String(page) })}`), [site.id, page])
  const changed = () => { void again(); reload() }
  const join = can('manage') && <button type="button" className={primary} onClick={() => setJoining(true)}><Plus aria-hidden className="size-4" />Join pages</button>
  if (!data) {
    return error
      ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void again()}>Try again</button></Blank>
      : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
  }
  return (
    <>
      {data.total === 0 ? (
        <Blank title="No pages have moved">
          <p className="max-w-[48ch] text-muted-foreground">When a page redirects to another, the two become one page with one history. If a page moved without a redirect, join them here.</p>
          {join}
        </Blank>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4">
            <div className="flex items-center justify-between gap-3 pb-2">
              <p className="text-muted-foreground" title="Each old address and its page’s new one are one page, with one history, everywhere figures are shown.">{plural(data.total, 'old address', 'old addresses')}</p>
              {join}
            </div>
            <ul className={`divide-y border-t ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
              {data.rows.map((move) => <Row key={move.id} site={site} move={move} changed={changed} />)}
            </ul>
          </div>
          <Foot total={data.total} page={data.page} size={data.page_size} set={(n) => change({ page: n > 1 ? String(n) : '' })} />
        </>
      )}
      {joining && can('manage') && <JoinDialog site={site} to={to ?? ''} close={() => { setJoining(false); change({ to: undefined }) }} saved={changed} />}
    </>
  )
}

function Row({ site, move, changed }: { site: Site; move: Move; changed: () => void }) {
  const can = useCan()
  const [busy, setBusy] = useState(false)
  const [wrong, setWrong] = useState('')
  const old = shortAddress(move.old, site.home)
  const flip = async () => {
    setBusy(true)
    setWrong('')
    try {
      await api.post(`/sites/${site.id}/moves/${move.id}/${move.apart ? 'together' : 'apart'}`, {})
      changed()
    } catch (e) {
      setWrong(e instanceof ApiError ? e.message : 'That didn’t work. Try again.')
    }
    setBusy(false)
  }
  return (
    <li className="py-3">
      <div className="flex gap-x-4 gap-y-1 max-sm:flex-wrap">
        <span title={move.how === 'redirect' ? 'When the redirect was first seen' : 'When it moved'} className="w-28 flex-none tabular-nums text-muted-foreground max-sm:basis-full">{move.day ? daysName(move.day, move.day) : 'Day not known'}</span>
        <div className="min-w-0 flex-1 max-sm:basis-full">
          <span className="flex font-medium"><PageLink site={site} page={move.page} /></span>
          <span className="block text-muted-foreground wrap-anywhere">{move.apart ? 'Kept apart from' : 'Was'} <a href={move.old} target="_blank" rel="noreferrer" className="hover:text-foreground hover:underline">{old}</a></span>
        </div>
        <span className="flex-none self-center text-muted-foreground">{move.how === 'redirect' ? 'Redirect' : move.by || 'Joined by hand'}</span>
        {can('manage') && <button type="button" className="btn flex-none self-center max-sm:ml-auto max-sm:h-10" disabled={busy} aria-label={`${move.apart ? 'Join again' : 'Separate'}: ${old}`} title={move.apart ? 'Make them one page again' : 'Make them two pages again, each with its own figures'} onClick={() => void flip()}>{move.apart ? 'Join again' : 'Separate'}</button>}
      </div>
      {wrong && <p role="alert" className="mt-2 text-over">{wrong}</p>}
    </li>
  )
}

function JoinDialog({ site, to, close, saved }: { site: Site; to: string; close: () => void; saved: () => void }) {
  const [many, setMany] = useState(false)
  const [old, setOld] = useState('')
  const [now, setNow] = useState(to)
  const [list, setList] = useState('')
  const [day, setDay] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [left, setLeft] = useState<Joined | null>(null)
  const ready = many ? list.trim() : old.trim() && now.trim()
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const { pairs, wrong } = many ? pairsOf(list) : { pairs: [{ old: old.trim(), new: now.trim() }], wrong: [] }
    setLeft(null)
    if (wrong.length) return setError(`Put an old address and a new one on ${wrong.length === 1 ? `line ${wrong[0]}` : `lines ${wrong.slice(0, 5).join(', ')}${wrong.length > 5 ? ' and others' : ''}`}`)
    setBusy(true)
    setError('')
    const all: Joined = { joined: 0, problems: [], outside: 0 }
    let sent = 0
    let failed = ''
    try {
      for (; sent < pairs.length; sent += AT_ONCE) {
        const said = await api.post<Joined>(`/sites/${site.id}/moves`, { moves: pairs.slice(sent, sent + AT_ONCE), ...(day && { day }) })
        all.joined += said.joined
        all.outside += said.outside
        all.problems.push(...said.problems)
      }
    } catch (e) {
      failed = e instanceof ApiError ? e.message : 'That didn’t save. Try again.'
    }
    if (all.joined) saved()
    if (!failed && !all.problems.length && !all.outside) return close()
    setError(failed)
    if (all.joined || all.problems.length) setLeft(all)
    // What is left to put right.
    if (many) setList([...all.problems, ...pairs.slice(sent)].map((p) => `${p.old}\t${p.new}`).join('\n'))
    else if (all.joined) setOld('')
    setBusy(false)
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Join pages</DialogTitle>
          <DialogDescription>The old address and the new one become one page, with one history. You can undo it.</DialogDescription>
        </DialogHeader>
        <form className="space-y-4" onSubmit={(e) => void submit(e)}>
          <span role="group" aria-label="How many" className="seg">
            <button type="button" aria-pressed={!many} className="max-sm:h-9!" onClick={() => setMany(false)}>One page</button>
            <button type="button" aria-pressed={many} className="max-sm:h-9!" onClick={() => setMany(true)}>A list</button>
          </span>
          {many ? (
            <label className="block space-y-1"><span className="block text-[12.5px] text-muted-foreground">Old and new address on each line</span>
              <textarea rows={7} required value={list} disabled={busy} wrap="off" placeholder={'/old-page  /new-page'} className={`${field} h-auto! resize-y py-2`} onChange={(e) => setList(e.target.value)} /></label>
          ) : (
            <>
              <label className="block space-y-1"><span className="block text-[12.5px] text-muted-foreground">Old address</span>
                <input required value={old} disabled={busy} placeholder="/old-page" autoComplete="off" className={field} onChange={(e) => setOld(e.target.value)} /></label>
              <label className="block space-y-1"><span className="block text-[12.5px] text-muted-foreground">New address</span>
                <input required value={now} disabled={busy} placeholder="/new-page" autoComplete="off" className={field} onChange={(e) => setNow(e.target.value)} /></label>
            </>
          )}
          <label className="block space-y-1"><span className="block text-[12.5px] text-muted-foreground">Day {many ? 'they' : 'it'} moved, if you know it</span>
            <input type="date" value={day} max={googleToday()} disabled={busy} className={field} onChange={(e) => setDay(e.target.value)} /></label>
          {error && <Notice tone="over">{error}</Notice>}
          {left && left.outside > 0 && <Notice>{plural(left.outside, 'old address is', 'old addresses are')} outside what this site covers, so no figures are added. The pages are joined.</Notice>}
          {left && left.problems.length > 0 && (
            <Notice tone="over">
              {left.joined > 0 && <p>{plural(left.joined, 'page')} joined. {plural(left.problems.length, 'was', 'were')} not:</p>}
              <ul className="max-h-32 overflow-y-auto">{left.problems.map((p, i) => <li key={i} className="wrap-anywhere">{many && `${p.old}: `}{p.why}</li>)}</ul>
            </Notice>
          )}
          <DialogFooter>
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>{left?.joined ? 'Close' : 'Cancel'}</button>
            <button className={primary} disabled={!ready || busy}>Join</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Where a page was before, for its panel. Its figures have those of every address here. */
export function OldAddresses({ site, page }: { site: Site; page: { id: string; address: string } }) {
  const can = useCan()
  const { data } = useLoad(() => api.get<MoveList>(`/sites/${site.id}/moves?${new URLSearchParams({ page_id: page.id })}`), [site.id, page.id])
  if (!data || (data.total === 0 && !can('manage'))) return null
  const at = `/sites/${site.id}/changes?kind=move`
  return (
    <section aria-label="Old addresses">
      <h3 className="mb-1 font-medium" title="Its figures have those of every address it had.">Old addresses</h3>
      <ul className="space-y-1">
        {data.rows.slice(0, 5).map((move) => <li key={move.id} className="flex gap-3"><span className="min-w-0 flex-1 wrap-anywhere">{shortAddress(move.old, site.home)}</span>{move.day && <span className="flex-none tabular-nums text-muted-foreground">{daysName(move.day, move.day)}</span>}</li>)}
      </ul>
      <p className="flex flex-wrap gap-x-4 pt-1">
        {data.total > 0 && <Link to={at} className="font-medium hover:underline">{data.total > 5 ? `See all ${data.total}` : 'See moved pages'}</Link>}
        {can('manage') && <Link to={`${at}&${new URLSearchParams({ to: page.address })}`} className="font-medium hover:underline">Add an old address</Link>}
      </p>
    </section>
  )
}
