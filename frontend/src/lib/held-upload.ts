import { ApiError, WORKSPACE_BACK } from './api'

/** What an upload was for went away (the editor closed, the image was removed) while it waited. */
export class Abandoned extends Error {
  constructor() {
    super('The upload was left behind')
  }
}

/**
 * Send a file. Refused because another tab moved the session (412), it waits until this tab
 * works in its workspace again, then sends it again: unless what it was for has gone (`gone`)
 * or `signal` aborts first, when it rejects with `Abandoned` and never sends it.
 */
export function sendWhenHere(send: (file: File) => Promise<string>, file: File, gone: () => boolean, signal: AbortSignal): Promise<string> {
  return new Promise((resolve, reject) => {
    const attempt = () => {
      if (gone() || signal.aborted) return reject(new Abandoned())
      send(file).then(resolve, (e: unknown) => {
        if (!(e instanceof ApiError && e.status === 412) || gone() || signal.aborted) return reject(e)
        const back = () => {
          signal.removeEventListener('abort', stop)
          attempt()
        }
        const stop = () => {
          window.removeEventListener(WORKSPACE_BACK, back)
          reject(new Abandoned())
        }
        window.addEventListener(WORKSPACE_BACK, back, { once: true })
        signal.addEventListener('abort', stop, { once: true })
      })
    }
    attempt()
  })
}
