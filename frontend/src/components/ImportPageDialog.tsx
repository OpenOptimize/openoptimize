import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from './ui/dialog'
import { Button } from './ui/button'
import { Input } from './ui/input'

export function ImportPageDialog({ onImport }: {
  /** Calls `hold` once the page is read and about to be saved: from then on it cannot be stopped. */
  onImport: (url: string, onProgress: (text: string) => void, signal: AbortSignal, hold: () => void) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [progress, setProgress] = useState('')
  const [saving, setSaving] = useState(false)
  const running = useRef<AbortController | null>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setError('')
    setProgress('Starting…')
    setBusy(true)
    const controller = new AbortController()
    running.current = controller
    try {
      // Only the import running now may hold the dialog; one cancelled earlier never touches it.
      await onImport(url.trim(), setProgress, controller.signal, () => {
        if (running.current !== controller) return
        setSaving(true)
        setProgress('Saving the draft…')
      })
      if (!controller.signal.aborted) setOpen(false)
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'We couldn’t import that page. Try again.')
    } finally {
      if (running.current === controller) {
        running.current = null
        setSaving(false)
        setBusy(false)
      }
    }
  }

  // Leaving the editor stops the import too, so nothing is saved after the person has gone.
  useEffect(() => () => running.current?.abort(), [])

  // Closing stops waiting for an import, so a stuck one never holds the editor. Once the page is
  // being saved it stays open: the draft is held still until the save is settled.
  const changeOpen = (next: boolean) => {
    if (!next && saving) return
    if (!next && running.current) {
      running.current.abort()
      running.current = null
      setBusy(false)
    }
    setOpen(next)
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger render={<button className="btn" />}>Import from URL</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Import a published page</DialogTitle>
          <DialogDescription>
            Bring the page’s main content into this draft and score it against your brief.
            <br />
            If we can’t read the page directly, we use the configured page-fetch service.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-3">
          <label className="grid gap-1.5">
            <span className="font-medium">Page URL</span>
            <Input type="url" required maxLength={2048} placeholder="https://example.com/article"
              value={url} onChange={(event) => setUrl(event.target.value)} disabled={busy} />
          </label>
          {error && <p className="text-over" role="alert">{error}</p>}
          {busy && <p className="text-muted-foreground" role="status">{progress}</p>}
          <Button type="submit" disabled={busy} className="justify-self-end">{error ? 'Try again' : 'Import page'}</Button>
        </form>
      </DialogContent>
    </Dialog>
  )
}
