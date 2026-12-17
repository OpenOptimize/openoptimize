import { useState, type FormEvent } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from './ui/dialog'
import { Button } from './ui/button'
import { Input } from './ui/input'

export function ImportPageDialog({ onImport }: { onImport: (url: string, onProgress: (text: string) => void) => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [progress, setProgress] = useState('')

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setError('')
    setProgress('Starting…')
    setBusy(true)
    try {
      await onImport(url.trim(), setProgress)
      setOpen(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'We couldn’t import that page. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!busy) setOpen(next) }}>
      <DialogTrigger render={<button className="btn" />}>Import from URL</DialogTrigger>
      <DialogContent showCloseButton={!busy}>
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
