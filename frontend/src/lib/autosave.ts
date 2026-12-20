// Saves a document, or the draft with its SEO title and description, a little after typing
// stops. A stale copy is told to reload instead of overwriting newer work, and once stale it
// sends nothing more.
import type { JSONContent } from '@tiptap/react'
import { ApiError } from './api'

export type SaveState = 'saved' | 'unsaved' | 'saving' | 'failed' | 'conflict'
export type SaveResult = { ok: true } | { ok: false; status: number }
export type Save<T = JSONContent> = (doc: T, revision: number) => Promise<{ revision: number }>

export const SAVE_AFTER = 1200
export const RETRY_AFTER = 5000

export class Autosave<T = JSONContent> {
  state: SaveState = 'saved'
  save: Save<T>
  private revision: number
  private latest: T | null = null
  private dirty = false
  private changes = 0
  private running: Promise<unknown> | null = null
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

  /** Something is still to be sent, or on its way, or was refused as stale and is only on this screen. */
  get pending(): boolean {
    return this.dirty || this.running !== null || this.state === 'conflict'
  }

  changed = (doc: T) => {
    if (this.state === 'conflict') return
    this.latest = doc
    this.dirty = true
    this.changes += 1
    this.set('unsaved')
    this.later(SAVE_AFTER)
  }

  flush = async () => {
    if (this.dropped || this.running || !this.dirty || !this.latest || this.state === 'conflict') return
    this.dirty = false
    const result = await this.send(this.latest)
    if (result.ok) {
      if (this.dirty) void this.flush()
      else this.set('saved')
    } else if (result.status !== 409) {
      this.dirty = true
      this.set('failed')
      this.later(RETRY_AFTER)
    }
  }

  /** Sends this document now, after any save under way, and says whether it was kept. Nothing is retried. */
  saveNow = async (doc: T): Promise<SaveResult> => {
    clearTimeout(this.timer)
    // Counted before waiting: anything changed from here on is newer than this document.
    const before = this.changes
    while (this.running) await this.running
    if (this.state === 'conflict') return { ok: false, status: 409 }
    const result = await this.send(doc)
    if (result.ok) {
      if (this.changes === before) {
        this.latest = doc
        this.dirty = false
        this.set('saved')
      } else {
        // Writing typed while this was on its way is newer: it is sent next, over this.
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
  }

  /** Sends what is waiting now, and returns once nothing is on its way. */
  settle = async () => {
    clearTimeout(this.timer)
    while (this.running) await this.running
    await this.flush()
  }

  /** The screen is showing this saver (again: in development React mounts a screen twice). */
  open = () => {
    this.disposed = false
  }

  /** Leaving the screen: send what is unsaved once, after any save under way, rather than lose it. */
  dispose = () => {
    clearTimeout(this.timer)
    this.disposed = true
    void (async () => {
      while (this.running) await this.running
      // Shown again (in development React mounts a screen twice): it saves as usual.
      if (!this.disposed || this.dropped) return
      if (!this.dirty || !this.latest || this.state === 'conflict') return
      this.dirty = false
      await this.send(this.latest)
    })()
  }

  /** Leaving after the writer agreed to lose what is unsaved: it is never sent. */
  discard = () => {
    clearTimeout(this.timer)
    this.dropped = true
    this.dirty = false
  }

  private async send(doc: T): Promise<SaveResult> {
    this.set('saving')
    const run = (async (): Promise<SaveResult> => {
      try {
        this.revision = (await this.save(doc, this.revision)).revision
        return { ok: true }
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0
        if (status === 409) this.set('conflict')
        return { ok: false, status }
      }
    })()
    this.running = run
    try {
      return await run
    } finally {
      this.running = null
    }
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
