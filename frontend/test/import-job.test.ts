import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../src/lib/api'
import { IMPORT_POLL_MS, IMPORT_START_LIMIT_MS, IMPORT_TIME_LIMIT_MS, ImportCancelled, runImport, type ImportJob } from '../src/lib/import'

const job = (status: ImportJob['status'], extra: Partial<ImportJob> = {}): ImportJob =>
  ({ id: 'job', status, progress: '', html: null, error: '', ...extra })
const noWait = () => Promise.resolve()

afterEach(() => vi.restoreAllMocks())

it('starts the import, reports progress and returns the page once the job is done', async () => {
  const post = vi.spyOn(api, 'postUnasked').mockResolvedValue(job('queued'))
  const get = vi.spyOn(api, 'get')
    .mockResolvedValueOnce(job('running', { progress: 'Reading the page' }))
    .mockResolvedValueOnce(job('running', { progress: 'Taking out the main content' }))
    .mockResolvedValueOnce(job('done', { html: '<p>Imported</p>' }))
  const progress: string[] = []
  const wait = vi.fn(noWait)
  expect(await runImport('brief', 'https://article.example/', (text) => progress.push(text), wait)).toMatchObject({ html: '<p>Imported</p>' })
  expect(post).toHaveBeenCalledWith('/briefs/brief/draft/import', { url: 'https://article.example/' })
  expect(get).toHaveBeenLastCalledWith('/briefs/brief/draft/import/job')
  expect(progress).toEqual(['Waiting to start…', 'Reading the page…', 'Taking out the main content…'])
  expect(wait).toHaveBeenCalledWith(IMPORT_POLL_MS)
})

it('shows the reason a job failed, so it can be tried again', async () => {
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
  vi.spyOn(api, 'get').mockResolvedValue(job('failed', { error: 'We couldn’t read that page.' }))
  await expect(runImport('brief', 'https://article.example/', () => {}, noWait)).rejects.toThrow('We couldn’t read that page.')
})

/** A clock that moves only when the test moves it. */
const clock = () => {
  let at = 0
  return { now: () => at, pass: (ms: number) => { at += ms } }
}

it('gives up on a job that never starts, rather than waiting for ever', async () => {
  const time = clock()
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('queued'))
  const get = vi.spyOn(api, 'get').mockResolvedValue(job('queued'))
  const wait = async (ms: number) => time.pass(ms)
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, undefined, time.now)).rejects.toThrow('background worker')
  // None is sent once the limit is reached.
  expect(get).toHaveBeenCalledTimes(IMPORT_START_LIMIT_MS / IMPORT_POLL_MS - 1)
})

it('gives up on a job left running by a worker that stopped', async () => {
  const time = clock()
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
  const get = vi.spyOn(api, 'get').mockResolvedValue(job('running', { progress: 'Reading the page' }))
  const wait = async (ms: number) => time.pass(ms)
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, undefined, time.now)).rejects.toThrow('taking too long')
  // None is sent once the limit is reached.
  expect(get).toHaveBeenCalledTimes(IMPORT_TIME_LIMIT_MS / IMPORT_POLL_MS - 1)
})

it('counts the time requests take towards its limits', async () => {
  const time = clock()
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
  // Each status request takes as long as the pause before it.
  const get = vi.spyOn(api, 'get').mockImplementation(async () => {
    time.pass(IMPORT_POLL_MS)
    return job('running')
  })
  const wait = async (ms: number) => time.pass(ms)
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, undefined, time.now)).rejects.toThrow('taking too long')
  expect(get).toHaveBeenCalledTimes(IMPORT_TIME_LIMIT_MS / IMPORT_POLL_MS / 2)
})

it('gives up on a status request that never answers', async () => {
  vi.useFakeTimers()
  try {
    vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
    vi.spyOn(api, 'get').mockReturnValue(new Promise<ImportJob>(() => {}))
    const outcome = runImport('brief', 'https://article.example/', () => {}, noWait).catch((e: Error) => e.message)
    await vi.advanceTimersByTimeAsync(IMPORT_TIME_LIMIT_MS)
    expect(await outcome).toContain('taking too long')
  } finally {
    vi.useRealTimers()
  }
})

it('gives up on a status request for a job not yet started at the start limit', async () => {
  vi.useFakeTimers()
  try {
    vi.spyOn(api, 'postUnasked').mockResolvedValue(job('queued'))
    vi.spyOn(api, 'get').mockReturnValue(new Promise<ImportJob>(() => {}))
    let outcome: string | undefined
    void runImport('brief', 'https://article.example/', () => {}, noWait).catch((e: Error) => { outcome = e.message })
    await vi.advanceTimersByTimeAsync(IMPORT_START_LIMIT_MS)
    expect(outcome).toContain('hasn’t started')
  } finally {
    vi.useRealTimers()
  }
})

it('gives up on a request to start an import at the start limit', async () => {
  vi.useFakeTimers()
  try {
    vi.spyOn(api, 'postUnasked').mockReturnValue(new Promise<ImportJob>(() => {}))
    let outcome: string | undefined
    void runImport('brief', 'https://article.example/', () => {}, noWait).catch((e: Error) => { outcome = e.message })
    await vi.advanceTimersByTimeAsync(IMPORT_START_LIMIT_MS)
    expect(outcome).toContain('hasn’t started')
  } finally {
    vi.useRealTimers()
  }
})

it('counts a slow request to start against the start limit for a job not yet started', async () => {
  vi.useFakeTimers()
  try {
    const answered = 15_000
    vi.spyOn(api, 'postUnasked').mockImplementation(() => new Promise<ImportJob>((resolve) => { setTimeout(() => resolve(job('queued')), answered) }))
    vi.spyOn(api, 'get').mockReturnValue(new Promise<ImportJob>(() => {}))
    let outcome: string | undefined
    void runImport('brief', 'https://article.example/', () => {}, noWait).catch((e: Error) => { outcome = e.message })
    await vi.advanceTimersByTimeAsync(IMPORT_START_LIMIT_MS)
    expect(outcome).toContain('hasn’t started')
  } finally {
    vi.useRealTimers()
  }
})

it('never pauses past the start limit before asking again', async () => {
  vi.useFakeTimers()
  try {
    vi.spyOn(api, 'postUnasked').mockImplementation(() => new Promise<ImportJob>((resolve) => { setTimeout(() => resolve(job('queued')), IMPORT_START_LIMIT_MS - 500) }))
    const get = vi.spyOn(api, 'get').mockReturnValue(new Promise<ImportJob>(() => {}))
    let outcome: string | undefined
    void runImport('brief', 'https://article.example/', () => {}).catch((e: Error) => { outcome = e.message })
    await vi.advanceTimersByTimeAsync(IMPORT_START_LIMIT_MS)
    expect(outcome).toContain('hasn’t started')
    expect(get).not.toHaveBeenCalled()
  } finally {
    vi.useRealTimers()
  }
})

it('never uses a page that arrives after the time limit', async () => {
  const time = clock()
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
  // The answer comes in just after the limit, before the request's own timer can fire.
  vi.spyOn(api, 'get').mockImplementation(async () => {
    time.pass(IMPORT_TIME_LIMIT_MS)
    return job('done', { html: '<p>Late</p>' })
  })
  const wait = async (ms: number) => time.pass(ms)
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, undefined, time.now)).rejects.toThrow('taking too long')
})

it('never uses a page from a request to start that answers after the start limit', async () => {
  const time = clock()
  vi.spyOn(api, 'postUnasked').mockImplementation(async () => {
    time.pass(IMPORT_START_LIMIT_MS)
    return job('done', { html: '<p>Late</p>' })
  })
  await expect(runImport('brief', 'https://article.example/', () => {}, noWait, undefined, time.now)).rejects.toThrow('hasn’t started')
})

it('says the import took too long when that limit comes first, even for a job put back in the queue', async () => {
  const time = clock()
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
  vi.spyOn(api, 'get')
    // Put back in the queue late enough that the time limit comes before the start limit.
    .mockImplementationOnce(async () => {
      time.pass(IMPORT_TIME_LIMIT_MS - IMPORT_START_LIMIT_MS + 1000 - time.now())
      return job('queued')
    })
    .mockImplementationOnce(async () => {
      time.pass(IMPORT_TIME_LIMIT_MS + 250 - time.now())
      return job('done', { html: '<p>Late</p>' })
    })
  const wait = async (ms: number) => time.pass(ms)
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, undefined, time.now)).rejects.toThrow('taking too long')
})

it('stops waiting once the import is cancelled', async () => {
  vi.spyOn(api, 'postUnasked').mockResolvedValue(job('running'))
  const get = vi.spyOn(api, 'get').mockResolvedValue(job('running'))
  const controller = new AbortController()
  const wait = vi.fn(async () => controller.abort())
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, controller.signal)).rejects.toBeInstanceOf(ImportCancelled)
  expect(get).not.toHaveBeenCalled()
})
