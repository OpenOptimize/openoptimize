import { api, askOverBudget, OverBudget, overBudget } from './api'

/** A page import running in the background on the server (decision 0037). */
export type ImportJob = {
  id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  progress: string
  html: string | null
  /** The page's own search title and meta description, and the last part of its address. */
  title?: string
  description?: string
  slug?: string
  /** What the page says when it is shared, where that is something else. */
  social_title?: string
  social_description?: string
  error: string
}

export type ImportedPage = { html: string; title: string; description: string; slug: string; socialTitle: string; socialDescription: string }

export const IMPORT_POLL_MS = 1000
/** Long enough for a busy worker to reach it; a worker that is not running never will. */
export const IMPORT_START_LIMIT_MS = 60_000
/** Long enough for one lost attempt to be put back after two minutes and tried again. */
export const IMPORT_TIME_LIMIT_MS = 180_000

/** Thrown when the person closes the dialog, so there is nothing to tell them. */
export class ImportCancelled extends Error {}

const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

const TOO_LONG = 'The import is taking too long. Check that the background worker is running, then try again.'
const NOT_STARTED = 'The import hasn’t started. Check that the background worker is running, then try again.'

/** Give up on a request that has not answered by the deadline, so a stalled one cannot hold the editor. */
function within<T>(request: Promise<T>, ms: number, message = TOO_LONG): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const late = new Promise<never>((_, fail) => { timer = setTimeout(() => fail(new Error(message)), Math.max(ms, 0)) })
  return Promise.race([request, late]).finally(() => clearTimeout(timer))
}

/** Start an import, report how it is going, and give back the page's main content as HTML, with what it says of itself. */
export async function runImport(
  briefId: string,
  url: string,
  onProgress: (text: string) => void,
  wait: (ms: number) => Promise<void> = pause,
  signal?: AbortSignal,
  now: () => number = Date.now,
): Promise<ImportedPage> {
  // Limits count real time, requests included, not only the pauses between them. Time spent deciding
  // whether to go over the monthly budget is not: the import starts only once it is agreed to.
  const path = `/briefs/${briefId}/draft/import`
  let started = now()
  let job: ImportJob
  try {
    job = await within(api.postUnasked<ImportJob>(path, { url }), IMPORT_START_LIMIT_MS, NOT_STARTED)
  } catch (e) {
    if (!(e instanceof OverBudget)) throw e
    job = await askOverBudget(e, () => {
      if (signal?.aborted) throw new ImportCancelled()
      started = now()
      return within(api.postUnasked<ImportJob>(overBudget(path), { url }), IMPORT_START_LIMIT_MS, NOT_STARTED)
    })
  }
  // An answer can arrive after the limit, before the request's own timer has fired.
  if (now() - started >= IMPORT_START_LIMIT_MS) throw new Error(NOT_STARTED)
  // A job not yet started has had since the request to start it, not since its answer.
  let queuedSince: number | null = started
  while (job.status === 'queued' || job.status === 'running') {
    if (signal?.aborted) throw new ImportCancelled()
    // A worker that stops mid-import leaves the job running; this stops the wait for it.
    if (now() - started >= IMPORT_TIME_LIMIT_MS) throw new Error(TOO_LONG)
    if (job.status === 'queued') {
      queuedSince ??= now()
      if (now() - queuedSince >= IMPORT_START_LIMIT_MS) {
        throw new Error(NOT_STARTED)
      }
      onProgress('Waiting to start…')
    } else {
      queuedSince = null
      onProgress(`${job.progress || 'Reading the page'}…`)
    }
    // A job not yet started is given up at the start limit, even while its status request stalls.
    const since = queuedSince
    const left = () => Math.min(
      IMPORT_TIME_LIMIT_MS - (now() - started),
      since === null ? Infinity : IMPORT_START_LIMIT_MS - (now() - since),
    )
    // The message names whichever limit comes first, so a job put back in the queue late is too long, not unstarted.
    const late = since !== null && since + IMPORT_START_LIMIT_MS < started + IMPORT_TIME_LIMIT_MS ? NOT_STARTED : TOO_LONG
    // The pause never runs past the limit, and no request starts after it.
    await wait(Math.max(Math.min(IMPORT_POLL_MS, left()), 0))
    if (signal?.aborted) throw new ImportCancelled()
    if (left() <= 0) throw new Error(late)
    job = await within(api.get<ImportJob>(`/briefs/${briefId}/draft/import/${job.id}`), left(), late)
    if (left() <= 0) throw new Error(late)
  }
  if (job.status === 'failed' || !job.html) throw new Error(job.error || 'We couldn’t import that page. Try again.')
  return { html: job.html, title: job.title ?? '', description: job.description ?? '', slug: job.slug ?? '', socialTitle: job.social_title ?? '', socialDescription: job.social_description ?? '' }
}
