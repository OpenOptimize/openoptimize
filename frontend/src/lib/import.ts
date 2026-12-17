import { api } from './api'

/** A page import running in the background on the server (decision 0037). */
export type ImportJob = {
  id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  progress: string
  html: string | null
  error: string
}

export const IMPORT_POLL_MS = 1000
/** Long enough for a busy worker to reach it; a worker that is not running never will. */
export const IMPORT_START_LIMIT_MS = 60_000

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/** Start an import, report how it is going, and give back the page's main content as HTML. */
export async function runImport(
  briefId: string,
  url: string,
  onProgress: (text: string) => void,
  wait: (ms: number) => Promise<void> = pause,
): Promise<string> {
  let job = await api.post<ImportJob>(`/briefs/${briefId}/draft/import`, { url })
  let queuedFor = 0
  while (job.status === 'queued' || job.status === 'running') {
    if (job.status === 'queued') {
      if (queuedFor >= IMPORT_START_LIMIT_MS) {
        throw new Error('The import hasn’t started. Check that the background worker is running, then try again.')
      }
      onProgress('Waiting to start…')
    } else {
      onProgress(`${job.progress || 'Reading the page'}…`)
    }
    await wait(IMPORT_POLL_MS)
    if (job.status === 'queued') queuedFor += IMPORT_POLL_MS
    job = await api.get<ImportJob>(`/briefs/${briefId}/draft/import/${job.id}`)
  }
  if (job.status === 'failed' || !job.html) throw new Error(job.error || 'We couldn’t import that page. Try again.')
  return job.html
}
