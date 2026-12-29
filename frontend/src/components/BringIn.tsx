import { useEffect, useRef, useState } from 'react'
import { Notice } from './Head'

/** Brings the live page a brief is for into its empty draft, without being asked. */
export function BringIn({ url, onImport }: {
  url: string
  /** As in the import dialog: `hold` is called once the page is being saved. */
  onImport: (url: string, onProgress: (text: string) => void, signal: AbortSignal, hold: () => void) => Promise<void>
}) {
  const [progress, setProgress] = useState('Bringing in your live page…')
  const [error, setError] = useState('')
  const latest = useRef(onImport)
  latest.current = onImport
  const running = useRef<AbortController | null>(null)

  const run = async () => {
    running.current?.abort()
    const controller = new AbortController()
    running.current = controller
    setError('')
    setProgress('Bringing in your live page…')
    try {
      // Someone who started writing meanwhile keeps what they wrote: the import is dropped.
      await latest.current(url, (text) => { if (!controller.signal.aborted) setProgress(text) }, controller.signal, () => setProgress('Saving the draft…'))
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'We couldn’t bring in your live page.')
    }
  }
  const start = useRef(run)
  start.current = run
  useEffect(() => {
    // A moment later, so a screen drawn twice at once (as in development) asks once.
    const timer = window.setTimeout(() => void start.current(), 0)
    return () => {
      window.clearTimeout(timer)
      running.current?.abort()
    }
  }, [url])

  return (
    <div className="mb-3">
      {error
        ? <Notice tone="over">{error}<button type="button" className="ml-2 font-semibold underline underline-offset-2" onClick={() => void run()}>Try again</button></Notice>
        : <Notice>{progress}</Notice>}
    </div>
  )
}
