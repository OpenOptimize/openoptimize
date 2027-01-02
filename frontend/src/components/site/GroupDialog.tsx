// Making or changing a group, with what it finds shown before it is saved.
import { useEffect, useState, type FormEvent } from 'react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { every, FIELDS, lines, read, ready, write, type Field, type Given } from '@/lib/filters'
import { count, plural, shortAddress } from '@/lib/sites'
import type { GroupKind, GroupPreview, Site, SiteGroupDetail } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'
import { Conditions } from './filters'

const RULES: Record<GroupKind, Field[]> = { page: ['address', 'tag'], query: ['query', 'query_is', 'query_words', 'branded'] }
const area = 'w-full resize-y rounded-lg border bg-background px-3 py-2 outline-none placeholder:text-muted-foreground focus:ring-2 focus:ring-ring'
export type Draft = Pick<SiteGroupDetail, 'kind' | 'name' | 'rules' | 'added' | 'removed' | 'priority'> & { id?: string }
export const blank = (kind: GroupKind): Draft => ({ kind, name: '', rules: '[]', added: [], removed: [], priority: false })

export function GroupDialog({ site, start, given, close, saved }: { site: Site; start: Draft; given: Given; close: () => void; saved: (id: string) => void }) {
  const { kind, id } = start
  const page = kind === 'page'
  const [name, setName] = useState(start.name)
  const [rules, setRules] = useState(() => read(start.rules))
  const [added, setAdded] = useState(start.added.join('\n'))
  const [removed, setRemoved] = useState(start.removed.join('\n'))
  const [priority, setPriority] = useState(start.priority)
  const [began] = useState(() => JSON.stringify([name, rules, added, removed, priority]))
  const [busy, setBusy] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState('')
  const fields = FIELDS.filter(([on]) => RULES[kind].includes(on) && (on !== 'tag' || !!given.tag?.length))
  const body = { rules: write(rules) || '[]', added: lines(added), removed: lines(removed) }
  const something = body.rules !== '[]' || body.added.length > 0
  // One left out would find something else than what is on screen.
  const unfinished = every(rules).some((rule) => !ready(rule))
  const can = !!name.trim() && something && !unfinished
  const sent = JSON.stringify({ kind, ...body })
  const [looked, setLooked] = useState(sent)
  useEffect(() => {
    const timer = window.setTimeout(() => setLooked(sent), 500)
    return () => window.clearTimeout(timer)
  }, [sent])
  const found = useLoad(() => {
    const ask = JSON.parse(looked) as typeof body
    return ask.rules !== '[]' || ask.added.length ? api.post<GroupPreview>(`/sites/${site.id}/groups/preview`, ask) : Promise.resolve(null)
  }, [looked])
  const at = `/sites/${site.id}/groups`
  const run = async (work: () => Promise<string>) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      saved(await work())
      close()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t save your changes. Try again.')
      setBusy(false)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!can) return
    const all = { name, priority, ...body }
    void run(async () => (await (id ? api.patch<SiteGroupDetail>(`${at}/${id}`, all) : api.post<SiteGroupDetail>(at, { kind, ...all }))).id)
  }
  // A press beside the dialog is easily a slip, so it doesn't throw work away.
  const touched = JSON.stringify([name, rules, added, removed, priority]) !== began
  const steady = found.fresh && looked === sent
  return (
    <Dialog open onOpenChange={(open, { reason }) => { if (!open && !busy && (!touched || reason === 'escape-key' || reason === 'close-press')) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[600px]">
        <form onSubmit={submit} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">{id ? `Edit ${start.name}` : page ? 'New page group' : 'New keyword group'}</DialogTitle>
            <DialogDescription>New {page ? 'pages' : 'searches'} that match the rules are added automatically.</DialogDescription>
          </DialogHeader>
          <label className="space-y-1.5"><span className="block font-medium">Name</span><input autoFocus={!id} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className={`${area} h-9 py-0 max-sm:h-10`} /></label>
          <fieldset className="flex min-w-0 flex-col gap-2">
            <legend className="mb-1.5 font-medium">Rules</legend>
            <Conditions rules group={rules} set={setRules} fields={fields} given={given} first={RULES[kind][0]!} />
            {unfinished && <p className="text-[12.5px] text-muted-foreground">Fill in every rule, or remove it, to save.</p>}
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="space-y-1.5"><span className="block font-medium">Always include</span><textarea rows={3} spellCheck={false} value={added} placeholder={page ? 'URLs or paths, one on each line' : 'Searches, one on each line'} onChange={(e) => setAdded(e.target.value)} className={area} /></label>
            <label className="space-y-1.5"><span className="block font-medium">Always leave out</span><textarea rows={3} spellCheck={false} value={removed} placeholder="One on each line" onChange={(e) => setRemoved(e.target.value)} className={area} /></label>
          </div>
          <label className="flex items-center gap-2" title="Priority groups are listed first, and one filter shows them all."><input type="checkbox" className="size-4 accent-(--brand)" checked={priority} onChange={(e) => setPriority(e.target.checked)} />Priority</label>
          {something && (
            <section aria-label="What this finds" className={steady ? '' : 'opacity-60'} aria-busy={!steady}>
              {found.error ? <p className="text-over">{found.error.message}</p>
                : !found.data ? <p className="text-muted-foreground">Looking…</p>
                  : found.data.total === 0 ? <p className="text-muted-foreground">{page ? 'No pages match yet.' : 'No searches match yet.'}</p>
                    : (
                      <>
                        <p className="mb-2">Finds {page ? plural(found.data.total, 'page') : plural(found.data.total, 'search', 'searches')}.{found.data.rows.some((r) => r.clicks !== null) && <span className="text-muted-foreground"> Clicks are from the last 28 days.</span>}</p>
                        <div className="max-h-[200px] overflow-y-auto rounded-lg border">
                          <ul className="divide-y">{found.data.rows.map((r) => <li key={r.name} className="flex items-baseline gap-3 px-3 py-1.5"><span className="min-w-0 wrap-anywhere">{page ? shortAddress(r.name, site.home) : r.name}</span>{r.clicks !== null && <span className="ml-auto flex-none tabular-nums">{count(r.clicks)}</span>}</li>)}</ul>
                        </div>
                      </>
                    )}
            </section>
          )}
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            {id && (deleting
              ? <button type="button" className="btn justify-center text-over sm:mr-auto max-sm:h-10" disabled={busy} onClick={() => void run(async () => { await api.delete(`${at}/${id}`); return '' })}>Delete this group</button>
              : <button type="button" className="btn justify-center sm:mr-auto max-sm:h-10" disabled={busy} onClick={() => setDeleting(true)}>Delete</button>)}
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={busy || !can}>Save</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
