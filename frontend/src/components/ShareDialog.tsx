import { useState, type FormEvent } from 'react'
import { Check, Copy } from 'lucide-react'
import { api, ApiError } from '@/lib/api'
import { ago } from '@/lib/format'
import type { ShareLink } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Guests } from './Guests'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from './ui/dialog'
import { Input } from './ui/input'

export const linkUrl = (token: string) => `${window.location.origin}/s/${token}`

export const viewUrl = (token: string) => `${window.location.origin}/view/${token}`

export function CopyLink({ token, url = linkUrl, className = 'btn' }: { token: string | null; url?: (token: string) => string; className?: string }) {
  const [copied, setCopied] = useState(false)
  if (token === null) {
    return <button type="button" className={className} disabled title="This link still opens, but it can’t be shown again because this server’s encryption key changed. End it and create a new one.">Can’t copy</button>
  }
  const copy = async () => {
    await navigator.clipboard.writeText(url(token))
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }
  return <button type="button" className={className} onClick={() => void copy()}>{copied ? <><Check className="size-4 text-good" />Copied</> : <><Copy className="size-4" />Copy link</>}</button>
}

const access = (l: ShareLink) => (!l.can_edit ? 'View only' : l.can_edit_brief ? 'Can write and change the instructions' : 'Can write')

function Links({ briefId, onChange }: { briefId: string; onChange?: () => void }) {
  const { data, reload } = useLoad(() => api.get<ShareLink[]>(`/briefs/${briefId}/links`), [briefId])
  const [label, setLabel] = useState('')
  const [canEdit, setCanEdit] = useState(true)
  const [canEditBrief, setCanEditBrief] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const active = (data ?? []).filter((l) => !l.revoked)

  const act = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    try {
      await work()
      await reload()
      onChange?.()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t update the link. Try again.')
    }
    setBusy(false)
  }
  const create = (e: FormEvent) => {
    e.preventDefault()
    void act(async () => { await api.post(`/briefs/${briefId}/links`, { label, can_edit: canEdit, can_edit_brief: canEdit && canEditBrief }); setLabel('') })
  }

  return (
    <>
      <form onSubmit={create} className="grid gap-3">
        <label className="grid gap-1.5">
          <span className="font-medium">Who is it for?</span>
          <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} placeholder="A name, so you can tell links apart" className="h-9" />
        </label>
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          <div className="seg">
            <button type="button" aria-pressed={canEdit} onClick={() => setCanEdit(true)}>Can write</button>
            <button type="button" aria-pressed={!canEdit} onClick={() => setCanEdit(false)}>View only</button>
          </div>
          <button disabled={busy} className="ml-auto flex h-8 flex-none items-center whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40">Create link</button>
        </div>
        {canEdit && (
          <label className="flex items-center gap-2">
            <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={canEditBrief} onChange={(e) => setCanEditBrief(e.target.checked)} />
            Can also change the instructions
          </label>
        )}
      </form>
      {error && <p role="alert" className="rounded-[10px] bg-(--over-bg) px-3 py-2 text-(--over-fg)">{error}</p>}
      {active.length > 0 && (
        <ul className="box divide-y">
          {active.map((l) => (
            <li key={l.id} className="flex items-center gap-2 px-3 py-2.5 max-sm:flex-wrap">
              <div className="min-w-0 flex-1 max-sm:basis-full">
                <div className="truncate font-medium">{l.label || 'Unnamed link'}</div>
                <div className="text-[12.5px] text-muted-foreground">{access(l)} · {l.last_used ? `opened ${ago(l.last_used).toLowerCase()}` : 'not opened yet'}</div>
              </div>
              <CopyLink token={l.token} />
              <button type="button" className="btn" disabled={busy} onClick={() => void act(() => api.delete(`/links/${l.id}`))}>End link</button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export function ShareDialog({ briefId, keyword, onChange }: { briefId: string; keyword: string; onChange?: () => void }) {
  return (
    <Dialog>
      <DialogTrigger render={<button className="ml-1 h-8 rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90" />}>Share</DialogTrigger>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[460px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Share with a writer</DialogTitle>
          <DialogDescription className="text-[13.5px]">A link opens "{keyword}" and its draft in the browser. The person needs no account and sees nothing else in your workspace.</DialogDescription>
        </DialogHeader>
        <Links briefId={briefId} onChange={onChange} />
        <Guests briefId={briefId} />
      </DialogContent>
    </Dialog>
  )
}
