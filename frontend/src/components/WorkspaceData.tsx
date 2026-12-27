// Export everything in the workspace, or delete it for good. Owners only (decision 0040).
import { useEffect, useState, type FormEvent } from 'react'
import { Download, Trash2 } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import type { WorkspaceExport, WorkspaceExports } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useCan } from '@/lib/session'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'
const danger = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-destructive px-3.5 font-semibold text-white hover:opacity-90 disabled:opacity-40'

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`
}

const when = (iso: string) => new Date(iso).toLocaleString('en-AU', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

function ExportRow({ item }: { item: WorkspaceExport }) {
  if (item.status === 'ready' && item.expires) {
    return (
      <div className="flex items-center gap-3 px-4 py-3 max-sm:flex-wrap max-sm:px-3.5">
        <div className="min-w-0 flex-1">
          <div className="truncate font-medium">{item.file_name}</div>
          <p className="text-[12.5px] text-muted-foreground">{fileSize(item.size)} · ready to download until {when(item.expires)}</p>
        </div>
        <a className="btn flex items-center gap-1.5" href={`/api/workspace/exports/${item.id}/download`} download>
          <Download className="size-3.5" /> Download
        </a>
      </div>
    )
  }
  if (item.status === 'failed') {
    return <div className="px-4 py-3 text-(--over-fg) max-sm:px-3.5">{item.error || 'The export could not be made. Try again.'}</div>
  }
  return (
    <div className="px-4 py-3 max-sm:px-3.5" role="status">
      <div className="font-medium">Making the export…</div>
      <p className="text-[12.5px] text-muted-foreground">Started {when(item.created)}. You can leave this page; it will be here when it is ready.</p>
    </div>
  )
}

type Target = { id: string; name: string }

// `target` is the workspace the dialog was opened for. The page checks back every few
// seconds while an export is being made, and a check can come back with a different
// workspace (signed in to another one in a second tab). The confirmation is then for a
// workspace no longer on the page, so it stops working rather than send the new id.
function DeleteDialog({ open, onOpenChange, target, current }: { open: boolean; onOpenChange: (o: boolean) => void; target: Target; current: Target }) {
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { name } = target
  const changed = current.id !== target.id || current.name !== target.name
  const matches = !changed && typed.trim() === name.trim()

  const close = (o: boolean) => {
    if (busy) return
    if (!o) {
      setTyped('')
      setError('')
    }
    onOpenChange(o)
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!matches || busy) return
    setBusy(true)
    setError('')
    try {
      // The id of the workspace on this page, so a stale tab cannot delete another one.
      await api.post('/workspace/delete', { workspace: target.id, name: typed })
      // Opens another workspace, or signs in again if this browser has none left.
      window.location.assign('/')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Delete {name}?</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            This deletes every brief, draft, image, share link, access token and webhook in the workspace, and signs out everyone in it who has no other workspace. It cannot be undone. If you might want anything back, close this and export the workspace first.
          </DialogDescription>
        </DialogHeader>
        <form className="flex flex-col gap-3" onSubmit={(e) => void submit(e)}>
          <label className="flex flex-col gap-1.5">
            <span>Type <strong className="font-semibold">{name}</strong> to confirm</span>
            <Input autoFocus autoComplete="off" spellCheck={false} value={typed} onChange={(e) => setTyped(e.target.value)} maxLength={200} className="h-9" />
          </label>
          {changed && <Notice tone="over">This page now shows a different workspace. Close this, reload the page and check which workspace you are deleting.</Notice>}
          {error && <Notice tone="over">{error}</Notice>}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="btn" disabled={busy} onClick={() => close(false)}>Cancel</button>
            <button type="submit" className={danger} disabled={!matches || busy}>
              <Trash2 className="size-3.5" /> {busy ? 'Deleting…' : 'Delete workspace for good'}
            </button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}

// `signedIn` is the workspace this page was loaded for. Deleting is bound to it: if the
// workspace the server now reports is another one (signed in to it in a second tab),
// nothing can be deleted from this page until it is reloaded.
export function WorkspaceData({ signedIn }: { signedIn?: Target }) {
  // Only an owner deletes a workspace; an admin exports it.
  const canDelete = useCan()('own')
  const { data, error, set, reload } = useLoad(() => api.get<WorkspaceExports>('/workspace/exports'), [])
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState('')
  // The workspace the delete dialog was opened for, kept while it is open.
  const [deleting, setDeleting] = useState<Target | null>(null)
  const list = data?.exports ?? []
  const name = data?.workspace ?? ''
  const id = data?.workspace_id ?? ''
  const working = list.some((e) => e.status === 'queued' || e.status === 'building')
  const stale = Boolean(signedIn && id && id !== signedIn.id)

  // Check back every few seconds while an export is being made.
  useEffect(() => {
    if (!working) return
    const timer = window.setInterval(() => void reload(), 3000)
    return () => window.clearInterval(timer)
  }, [working, reload])

  const start = async () => {
    setBusy(true)
    setSaid('')
    try {
      // Bound to the workspace this page was loaded for, as deleting is.
      const made = await api.post<WorkspaceExport>('/workspace/exports', { workspace: signedIn?.id ?? id })
      set({ workspace: name, workspace_id: id, hours: data?.hours ?? 24, exports: [made, ...list.filter((e) => e.id !== made.id)] })
    } catch (err) {
      setSaid(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const hours = data?.hours ?? 24
  return (
    <>
      <section className="mt-10" aria-labelledby="export-heading">
        <h2 id="export-heading" className="font-semibold">Export this workspace</h2>
        <p className="mt-1 text-muted-foreground">
          One zip file with every brief, every draft as JSON and Markdown, instructions for writers, uploaded images, share links (without their addresses), the people in the workspace and its settings. Passwords, access tokens and webhook secrets are never included. The download is for you only and works for {hours} hours.
        </p>
        {error && <div className="mt-3"><Notice tone="over">{error.message}</Notice></div>}
        {/* A stale page lists another workspace's exports: none are offered from it. */}
        {list.length > 0 && !stale && (
          <div className="box mt-4 divide-y">
            {list.map((item) => <ExportRow key={item.id} item={item} />)}
          </div>
        )}
        <div className="mt-4">
          <button type="button" className={primary} disabled={busy || working || !id || stale} onClick={() => void start()}>
            {working ? 'Making the export…' : 'Export workspace'}
          </button>
        </div>
        {stale && <div className="mt-3"><Notice tone="over">You are now signed in to a different workspace, in another tab. Reload this page before exporting.</Notice></div>}
        {said && <div className="mt-3"><Notice tone="over">{said}</Notice></div>}
      </section>

      {canDelete && <section className="mt-10" aria-labelledby="delete-heading">
        <h2 id="delete-heading" className="font-semibold">Delete this workspace</h2>
        <p className="mt-1 text-muted-foreground">
          Deletes everything in <strong className="font-semibold wrap-anywhere text-foreground">{name}</strong> for good. People in no other workspace are signed out and lose their account. This cannot be undone, so export the workspace first if you might want anything back.
        </p>
        <div className="mt-4">
          <button type="button" className="btn flex items-center gap-1.5 text-(--over-fg)" disabled={!name || !id || stale} onClick={() => setDeleting({ id: signedIn?.id ?? id, name })}>
            <Trash2 className="size-3.5" /> Delete workspace…
          </button>
        </div>
        {stale && <div className="mt-3"><Notice tone="over">You are now signed in to a different workspace, in another tab. Reload this page before deleting anything.</Notice></div>}
      </section>}
      {deleting && (
        <DeleteDialog open onOpenChange={(o) => { if (!o) setDeleting(null) }} target={deleting} current={{ id, name }} />
      )}
    </>
  )
}
