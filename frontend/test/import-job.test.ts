import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../src/lib/api'
import { IMPORT_POLL_MS, IMPORT_START_LIMIT_MS, IMPORT_TIME_LIMIT_MS, ImportCancelled, runImport, type ImportJob } from '../src/lib/import'

const job = (status: ImportJob['status'], extra: Partial<ImportJob> = {}): ImportJob =>
  ({ id: 'job', status, progress: '', html: null, error: '', ...extra })
const noWait = () => Promise.resolve()

afterEach(() => vi.restoreAllMocks())

it('starts the import, reports progress and returns the page once the job is done', async () => {
  const post = vi.spyOn(api, 'post').mockResolvedValue(job('queued'))
  const get = vi.spyOn(api, 'get')
    .mockResolvedValueOnce(job('running', { progress: 'Reading the page' }))
    .mockResolvedValueOnce(job('running', { progress: 'Taking out the main content' }))
    .mockResolvedValueOnce(job('done', { html: '<p>Imported</p>' }))
  const progress: string[] = []
  const wait = vi.fn(noWait)
  expect(await runImport('brief', 'https://article.example/', (text) => progress.push(text), wait)).toBe('<p>Imported</p>')
  expect(post).toHaveBeenCalledWith('/briefs/brief/draft/import', { url: 'https://article.example/' })
  expect(get).toHaveBeenLastCalledWith('/briefs/brief/draft/import/job')
  expect(progress).toEqual(['Waiting to start…', 'Reading the page…', 'Taking out the main content…'])
  expect(wait).toHaveBeenCalledWith(IMPORT_POLL_MS)
})

it('shows the reason a job failed, so it can be tried again', async () => {
  vi.spyOn(api, 'post').mockResolvedValue(job('running'))
  vi.spyOn(api, 'get').mockResolvedValue(job('failed', { error: 'We couldn’t read that page.' }))
  await expect(runImport('brief', 'https://article.example/', () => {}, noWait)).rejects.toThrow('We couldn’t read that page.')
})

it('gives up on a job that never starts, rather than waiting for ever', async () => {
  vi.spyOn(api, 'post').mockResolvedValue(job('queued'))
  const get = vi.spyOn(api, 'get').mockResolvedValue(job('queued'))
  await expect(runImport('brief', 'https://article.example/', () => {}, noWait)).rejects.toThrow('background worker')
  expect(get).toHaveBeenCalledTimes(IMPORT_START_LIMIT_MS / IMPORT_POLL_MS)
})

it('gives up on a job left running by a worker that stopped', async () => {
  vi.spyOn(api, 'post').mockResolvedValue(job('running'))
  const get = vi.spyOn(api, 'get').mockResolvedValue(job('running', { progress: 'Reading the page' }))
  await expect(runImport('brief', 'https://article.example/', () => {}, noWait)).rejects.toThrow('taking too long')
  expect(get).toHaveBeenCalledTimes(IMPORT_TIME_LIMIT_MS / IMPORT_POLL_MS)
})

it('stops waiting once the import is cancelled', async () => {
  vi.spyOn(api, 'post').mockResolvedValue(job('running'))
  const get = vi.spyOn(api, 'get').mockResolvedValue(job('running'))
  const controller = new AbortController()
  const wait = vi.fn(async () => controller.abort())
  await expect(runImport('brief', 'https://article.example/', () => {}, wait, controller.signal)).rejects.toBeInstanceOf(ImportCancelled)
  expect(get).not.toHaveBeenCalled()
})
