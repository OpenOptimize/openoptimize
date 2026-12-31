// Saves a document, or the draft with its SEO title and description, a little after typing
// stops. A stale copy is told to reload instead of overwriting newer work, and once stale it
// sends nothing more. A save the server refuses outright (400) is not sent again until something
// changes: the same body would be refused the same way, and the reason is shown instead.
import type { JSONContent } from '@tiptap/react'
import { ApiError } from './api'

export type SaveState = 'saved' | 'unsaved' | 'saving' | 'failed' | 'conflict' | 'refused'
export type SaveResult = { ok: true } | { ok: false; status: number }
export type Save<T = JSONContent> = (doc: T, revision: number) => Promise<{ revision: number }>

export const SAVE_AFTER = 1200
export const RETRY_AFTER = 5000

/** The server read the save and said no, so sending it again changes nothing. */
const refusedOutright = (status: number) => status === 400 || status === 413 || status === 422 || notAllowed(status)
/** This person or link can't write here any more, or what they wrote in has gone. */
const notAllowed = (status: number) => status === 403 || status === 404

export class Autosave<T = JSONContent> {
  state: SaveState = 'saved'
  /** Why the server refused the last save, while the state is `refused`. */
  reason = ''
  /** The last save was refused because it is no longer allowed, while the state is `refused`. */
  shut = false
  /** Something typed was refused as stale: it is on this screen and not in what the server holds. */
  unsent = false
  private lastError = ''
  save: Save<T>
  private revision: number
  private latest: T | null = null
  private dirty = false
  private changes = 0
  // Every save in turn, with what it records once answered: the next starts only after that,
  // so none is sent over a revision another has not finished taking in.
  private busy: Promise<void> | null = null
  private timer: ReturnType<typeof setTimeout> | undefined
  // Once the editor is gone, its last save is sent once and never retried: writing left behind
  // must not be saved later, when the reason it failed has passed.
  private disposed = false
  // The writer agreed to lose what is unsaved: nothing more is sent.
  private dropped = false
  private onState: (state: SaveState) => void

  constructor(revision: number, save: Save<T>, onState: (state: SaveState) => void = () => {}) {
    this.revision = revision
    this.save = save
    this.onState = onState
  }

  /** The revision the server last kept for this document. */
  get saved(): number {
    return this.revision
  }

  /** Something is still to be sent, or on its way, or was refused as stale and is only on this screen
   * and nobody has agreed to lose it. */
  get pending(): boolean {
    return this.dirty || this.busy !== null || (this.state === 'conflict' && !this.dropped)
  }

  /** Something typed is not in what the server holds. A stale copy that nobody typed in has nothing to lose. */
  get losing(): boolean {
    return this.state === 'conflict' ? this.unsent : this.pending
  }

  changed = (doc: T) => {
    if (this.state === 'conflict' || this.dropped) return
    this.latest = doc
    this.dirty = true
    this.changes += 1
    this.set('unsaved')
    this.later(SAVE_AFTER)
  }

  /** Sends what is waiting, after any save under way. Writing typed while it was on its way is
   * sent next, behind anything already waiting its turn; `settle` waits for all of it. */
  flush = (): Promise<void> =>
    this.queue(async () => {
      if (!this.dirty || !this.latest || this.dropped || this.state === 'conflict') return
      this.dirty = false
      const result = await this.send(this.latest, true)
      if (result.ok) {
        if (this.dirty) void this.flush()
        else this.set('saved')
      } else if (result.status !== 409) {
        // Dropped meanwhile (the tab stopped, or the writer left): nothing is tried again.
        if (this.dropped) {
          this.set('failed')
          return
        }
        // What was typed is kept and still counts as unsaved, so leaving warns; the next change sends it afresh.
        this.dirty = true
        if (refusedOutright(result.status)) {
          this.reason = this.lastError
          this.shut = notAllowed(result.status)
          this.set('refused')
        } else {
          this.set('failed')
          this.later(RETRY_AFTER)
        }
      }
    })

  /** Sends this document now, after any save under way, and says whether it was kept. Nothing is retried. */
  saveNow = (doc: T): Promise<SaveResult> => {
    clearTimeout(this.timer)
    // Counted before waiting: anything changed from here on is newer than this document.
    const before = this.changes
    return this.queue(async (): Promise<SaveResult> => {
      if (this.state === 'conflict') return { ok: false, status: 409 }
      const result = await this.send(doc)
      if (result.ok) {
        if (this.changes === before) {
          this.latest = doc
          this.dirty = false
          this.set('saved')
        } else {
          // Writing typed while this was on its way is newer: it is sent next, over this,
          // even if a save that went first already sent it.
          this.dirty = true
          void this.flush()
        }
      } else if (result.status !== 409) {
        // Earlier changes that were waiting still go; this document does not.
        if (this.dirty) {
          this.set('failed')
          this.later(RETRY_AFTER)
        } else this.set('saved')
      }
      return result
    })
  }

  /** Has the server change this document itself, in turn with the saves, and takes on the revision that
   * gives. Refused while anything is still to be saved, as the change would be saved over by it. */
  replace = (op: (revision: number) => Promise<{ revision: number }>): Promise<SaveResult & { error?: string }> =>
    this.queue(async (): Promise<SaveResult & { error?: string }> => {
      if (this.state === 'conflict') return { ok: false, status: 409 }
      if (this.dirty || this.dropped) return { ok: false, status: 0 }
      try {
        this.revision = (await op(this.revision)).revision
        this.latest = null
        return { ok: true }
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0
        if (status === 409) this.set('conflict')
        return { ok: false, status, error: e instanceof ApiError ? e.message : undefined }
      }
    })

  /** Sends what is waiting now, and returns once nothing is on its way. */
  settle = async () => {
    clearTimeout(this.timer)
    await this.flush()
    while (this.busy) await this.busy
  }

  /** The screen is showing this saver (again: in development React mounts a screen twice). */
  open = () => {
    this.disposed = false
  }

  /** Leaving the screen: send what is unsaved once, after any save under way, rather than lose it. */
  dispose = () => {
    clearTimeout(this.timer)
    this.disposed = true
    void this.queue(async () => {
      // Shown again (in development React mounts a screen twice): it saves as usual.
      if (!this.disposed || this.dropped) return
      if (!this.dirty || !this.latest || this.state === 'conflict') return
      this.dirty = false
      await this.send(this.latest, true)
    })
  }

  /** Never send what is unsaved: the writer agreed to lose it on leaving, or the tab stopped
   * writing and kept it in the browser instead. */
  discard = () => {
    clearTimeout(this.timer)
    this.dropped = true
    this.dirty = false
    this.unsent = false
  }

  /** `typed` when the document holds typing that has not been saved. */
  private async send(doc: T, typed = false): Promise<SaveResult> {
    this.set('saving')
    try {
      this.revision = (await this.save(doc, this.revision)).revision
      return { ok: true }
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0
      if (status === 409) {
        // Before the state, which the screen acts on.
        this.unsent = typed || this.dirty
        this.set('conflict')
      }
      this.lastError = e instanceof ApiError ? e.message : ''
      return { ok: false, status }
    }
  }

  private queue<R>(op: () => Promise<R>): Promise<R> {
    // Nothing under way: started at once, as a caller that sends now expects.
    const result = this.busy ? this.busy.then(op) : op()
    const done = result.then(
      () => undefined,
      () => undefined,
    )
    this.busy = done
    void done.then(() => {
      if (this.busy === done) this.busy = null
    })
    return result
  }

  private later(ms: number) {
    clearTimeout(this.timer)
    if (this.disposed) return
    this.timer = setTimeout(() => void this.flush(), ms)
  }

  private set(state: SaveState) {
    if (this.state === state) return
    this.state = state
    this.onState(state)
  }
}
