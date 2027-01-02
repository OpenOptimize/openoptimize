// The Bing Webmaster Tools keys of a workspace, and the sites they can read (decision 0180).
// Owners and admins only.
import { useId, useState, type FormEvent } from 'react'
import { KeyRound, Trash2 } from 'lucide-react'
import { day, failed, PROBLEMS } from '@/components/bing'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { BingFoundList, BingKey } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const hint = 'text-[12.5px] text-muted-foreground'

const named = (k: BingKey) => k.name || 'API key'

function AddKey({ onClose, onAdded }: { onClose: () => void; onAdded: (keys: BingKey[]) => void }) {
  const [name, setName] = useState('')
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const save = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setProblem('')
    try {
      onAdded(await api.post<BingKey[]>('/bing/keys', { name, key: key.trim() }))
    } catch (err) {
      setProblem(failed(err))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="max-h-[90vh] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Add a Bing API key</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            In Bing Webmaster Tools, open Settings, then API access, and generate a key. One key reads every site you have verified there.
          </DialogDescription>
        </DialogHeader>
        {problem && <Notice tone="over">{problem}</Notice>}
        <form onSubmit={(e) => void save(e)} className="grid gap-3">
          <label className="grid gap-1.5">
            <span className="font-medium">API key</span>
            <Input required autoFocus type="password" autoComplete="off" spellCheck={false} minLength={8} maxLength={200} value={key} onChange={(e) => setKey(e.target.value)} className="h-9 font-mono text-[12.5px]" />
          </label>
          <label className="grid gap-1.5">
            <span className="font-medium">Name (optional)</span>
            <Input maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className="h-9" />
            <span className={hint}>Whose Bing account it is, if you add more than one.</span>
          </label>
          <p className={hint}>
            Bing has no read-only key, so this one could also change things at Bing. OpenOptimize only reads. It is stored encrypted and never shown again.
          </p>
          <button disabled={busy} className={`ml-auto ${primary}`}>{busy ? 'Checking…' : 'Add key'}</button>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function RemoveKey({ row, onClose, onRemoved }: { row: BingKey; onClose: () => void; onRemoved: (keys: BingKey[]) => void }) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const remove = async () => {
    setBusy(true)
    setProblem('')
    try {
      onRemoved(await api.delete<BingKey[]>(`/bing/keys/${row.id}`))
    } catch (err) {
      setProblem(failed(err))
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold wrap-anywhere">Remove {named(row)}?</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            Imported figures stay. Sites only this key can read stop getting new ones. To end the key itself, delete it in Bing Webmaster Tools too.
          </DialogDescription>
        </DialogHeader>
        {problem && <Notice tone="over">{problem}</Notice>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
          <button type="button" className={danger} disabled={busy} onClick={() => void remove()}>
            <Trash2 className="size-3.5" />{busy ? 'Removing…' : 'Remove key'}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** Asked of Bing each time, so it is only here while there is a key. */
function Found({ held }: { held: string }) {
  const { data, error, loading, fresh } = useLoad(() => api.get<BingFoundList>('/bing/sites'), [held])
  if (loading && !fresh) return <p className={hint}>Asking Bing which sites these keys can read…</p>
  if (error) return <Notice tone="over">{error.message}</Notice>
  if (!data) return null
  const problems = [...new Set(Object.values(data.problems))]
  return (
    <>
      {problems.map((p) => <Notice key={p} tone="over">{PROBLEMS[p]}</Notice>)}
      {data.sites.length > 0 ? (
        <ul className="box divide-y" aria-label="Sites at Bing">
          {data.sites.map((s) => (
            <li key={s.url} className="px-4 py-2.5 max-sm:px-3.5">
              <div className="font-medium wrap-anywhere">{s.url}</div>
              <p className={hint}>
                {s.sites.length > 0 ? `Used by ${s.sites.map((u) => u.name).join(', ')}` : 'Not used by a site'}
                {s.key_id === null ? ' · no key can read it now' : !s.verified && ' · not verified at Bing'}
              </p>
            </li>
          ))}
        </ul>
      ) : problems.length === 0 && (
        <div className="box px-4 py-4 text-muted-foreground">These keys can read no sites. Add and verify the site in Bing Webmaster Tools.</div>
      )}
      <p className={hint}>Choose a site&rsquo;s Bing site under Settings, then Sites.</p>
    </>
  )
}

export function BingKeys() {
  const heading = useId()
  const { data, error, loading, set } = useLoad(() => api.get<BingKey[]>('/bing/keys'), [])
  const [adding, setAdding] = useState(false)
  const [removing, setRemoving] = useState<BingKey | null>(null)
  // Those who can't manage the workspace are not offered this.
  if (error?.status === 403) return null
  return (
    <section aria-labelledby={heading} className="mt-9">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-[320px]">
          <h2 id={heading} className="text-[15px] font-semibold">Bing Webmaster Tools</h2>
          <p className="mt-1 text-muted-foreground">Add an API key to bring in how your sites do in Bing.</p>
        </div>
        {data && <button type="button" className={primary} onClick={() => setAdding(true)}><KeyRound className="size-3.5" /> Add API key</button>}
      </div>
      <div className="mt-4 grid gap-4">
        {error && <Notice tone="over">{error.message}</Notice>}
        {!data && loading && <p className="py-4 text-muted-foreground">Loading…</p>}
        {data && data.length === 0 && <div className="box px-4 py-5 text-muted-foreground">No key added yet.</div>}
        {data && data.length > 0 && (
          <>
            <ul className="box divide-y" aria-label="Bing API keys">
              {data.map((k) => (
                <li key={k.id} className="grid gap-2 px-4 py-3 max-sm:px-3.5">
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <h3 className="min-w-0 font-medium wrap-anywhere">{named(k)}</h3>
                        <span className="tag h-[20px]! px-2! text-[11px]!" data-status={k.problem ? 'over' : 'ok'}>{k.problem ? 'Refused' : 'Added'}</span>
                      </div>
                      <p className={hint}>Added {day(k.added.slice(0, 10))}{k.added_by && ` by ${k.added_by}`}</p>
                    </div>
                    <button type="button" className="btn grid place-items-center" onClick={() => setRemoving(k)} aria-label={`Remove ${named(k)}`}><Trash2 className="size-3.5" /></button>
                  </div>
                  {k.problem === 'refused' && <Notice tone="over">Bing no longer accepts this key. Generate a new one, add it here and remove this one.</Notice>}
                </li>
              ))}
            </ul>
            <Found held={data.map((k) => `${k.id} ${k.problem}`).join()} />
          </>
        )}
      </div>
      {adding && <AddKey onClose={() => setAdding(false)} onAdded={(keys) => { set(keys); setAdding(false) }} />}
      {removing && <RemoveKey row={removing} onClose={() => setRemoving(null)} onRemoved={(keys) => { set(keys); setRemoving(null) }} />}
    </section>
  )
}
