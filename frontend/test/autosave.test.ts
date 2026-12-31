import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../src/lib/api'
import { Autosave, RETRY_AFTER, SAVE_AFTER } from '../src/lib/autosave'

const doc = (text: string) => ({ type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text }] }] })

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => { vi.useRealTimers() })

describe('Autosave', () => {
  it('saves a little after typing stops, with the latest revision', async () => {
    const save = vi.fn(async (_d: unknown, revision: number) => ({ revision: revision + 1 }))
    const saver = new Autosave(3, save)
    saver.changed(doc('a'))
    saver.changed(doc('ab'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(save).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenLastCalledWith(doc('ab'), 3)
    expect(saver.state).toBe('saved')
  })

  it('stops saving once the copy is stale, whatever changes after', async () => {
    const save = vi.fn(async () => { throw new ApiError(409, 'Changed somewhere else') })
    const saver = new Autosave(1, save)
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('conflict')
    // Making the editor read only can report one more change. It must not send the stale copy again.
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('does not send a body the server refused again, says why, and keeps it as unsaved', async () => {
    const save = vi.fn(async () => { throw new ApiError(400, 'The slug can use lower case letters, digits and hyphens only') })
    const saver = new Autosave(1, save)
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('refused')
    expect(saver.reason).toBe('The slug can use lower case letters, digits and hyphens only')
    // What was typed is kept for leaving to warn about, and nothing is resent however long it waits.
    expect(saver.pending).toBe(true)
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 10)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('sends again when something changes after a refusal, and recovers once it is accepted', async () => {
    let refuse = true
    const save = vi.fn(async (_d: unknown, revision: number) => {
      if (refuse) throw new ApiError(400, 'Refused')
      return { revision: revision + 1 }
    })
    const saver = new Autosave(1, save)
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('refused')
    refuse = false
    saver.changed(doc('ab'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(save).toHaveBeenCalledTimes(2)
    expect(saver.state).toBe('saved')
    expect(saver.pending).toBe(false)
  })

  it('still retries a failure that is not a refusal, such as the server being down', async () => {
    const save = vi.fn(async () => { throw new ApiError(503, 'Offline') })
    const saver = new Autosave(1, save)
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('failed')
    await vi.advanceTimersByTimeAsync(RETRY_AFTER)
    expect(save).toHaveBeenCalledTimes(2)
  })

  it('counts a refused stale copy as not saved, so leaving the page warns', async () => {
    const saver = new Autosave(1, async () => { throw new ApiError(409, 'Changed somewhere else') })
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('conflict')
    expect(saver.pending).toBe(true)
  })

  it('says whether a refused stale copy holds anything typed', async () => {
    const stale = async () => { throw new ApiError(409, 'Changed somewhere else') }
    const typed = new Autosave(1, stale)
    typed.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(typed.losing).toBe(true)
    typed.discard()
    expect([typed.losing, typed.pending]).toEqual([false, false])
    // Refused while putting a version back: everything on the screen had been saved.
    const idle = new Autosave(1, stale)
    expect(await idle.replace(stale)).toMatchObject({ ok: false, status: 409 })
    expect([idle.state, idle.losing]).toEqual(['conflict', false])
  })

  it('stops trying once it may no longer write, until something changes', async () => {
    let shut = true
    const save = vi.fn(async (_d: unknown, revision: number) => {
      if (shut) throw new ApiError(403, 'View only')
      return { revision: revision + 1 }
    })
    const saver = new Autosave(1, save)
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER + RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(1)
    expect([saver.state, saver.shut, saver.pending]).toEqual(['refused', true, true])
    shut = false
    saver.changed(doc('b'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('saved')
  })

  it('lets the server change the document in turn, and never over something still to be saved', async () => {
    const save = vi.fn(async (_d: unknown, revision: number) => ({ revision: revision + 1 }))
    const saver = new Autosave(1, save)
    const op = vi.fn(async (revision: number) => ({ revision: revision + 1 }))
    saver.changed(doc('a'))
    expect(await saver.replace(op)).toEqual({ ok: false, status: 0 })
    await saver.settle()
    expect(await saver.replace(op)).toEqual({ ok: true })
    expect(op).toHaveBeenCalledExactlyOnceWith(2)
    saver.changed(doc('b'))
    await saver.settle()
    expect(save).toHaveBeenLastCalledWith(doc('b'), 3)
  })

  it('sends once on leaving, and never again after a refusal, so writing left behind is not saved later', async () => {
    // A tab whose session moved to another workspace: refused until it is moved back.
    let moved = true
    const save = vi.fn(async (_d: unknown, revision: number) => {
      if (moved) throw new ApiError(412, 'This tab shows another workspace')
      return { revision: revision + 1 }
    })
    const saver = new Autosave(1, save)
    saver.changed(doc('left behind'))
    saver.dispose()
    await vi.advanceTimersByTimeAsync(0)
    expect(save).toHaveBeenCalledTimes(1)
    moved = false
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('never sends what the writer agreed to lose on leaving, even once the reason it failed has passed', async () => {
    let moved = true
    const save = vi.fn(async (_d: unknown, revision: number) => {
      if (moved) throw new ApiError(412, 'This tab shows another workspace')
      return { revision: revision + 1 }
    })
    const saver = new Autosave(1, save)
    saver.changed(doc('let go'))
    await saver.settle()
    expect(saver.pending).toBe(true)
    // "Leave anyway?" answered yes; then the screen goes.
    moved = false
    saver.discard()
    saver.dispose()
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('sends writing typed during a save that then fails, once, when the editor closes', async () => {
    let finish!: (fail: boolean) => void
    const save = vi.fn((_d: unknown, revision: number) => {
      if (save.mock.calls.length > 1) return Promise.resolve({ revision: revision + 1 })
      return new Promise<{ revision: number }>((resolve, reject) => {
        finish = (fail) => (fail ? reject(new ApiError(0, 'Offline')) : resolve({ revision: revision + 1 }))
      })
    })
    const saver = new Autosave(1, save)
    saver.changed(doc('A'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(save).toHaveBeenCalledTimes(1)
    saver.changed(doc('AB'))
    saver.dispose()
    finish(true)
    await vi.advanceTimersByTimeAsync(0)
    expect(save).toHaveBeenCalledTimes(2)
    expect(save).toHaveBeenLastCalledWith(doc('AB'), 1)
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(2)
  })

  it('saves as usual when the screen is shown again after closing (development mounts twice)', async () => {
    const save = vi.fn(async (_d: unknown, revision: number) => ({ revision: revision + 1 }))
    const saver = new Autosave(1, save)
    saver.open()
    saver.dispose()
    saver.open()
    saver.changed(doc('typed'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(save).toHaveBeenCalledTimes(1)
    expect(saver.state).toBe('saved')
  })

  it('never sends older writing over a document saved now, when leaving during that save', async () => {
    const answers: (() => void)[] = []
    const save = vi.fn((_d: unknown, revision: number) => new Promise<{ revision: number }>((ok) => { answers.push(() => ok({ revision: revision + 1 })) }))
    const saver = new Autosave(1, save)
    saver.changed(doc('before the move'))
    const now = saver.saveNow(doc('after the move'))
    const leaving = saver.settle()
    saver.dispose()
    answers.shift()!()
    expect(await now).toEqual({ ok: true })
    await leaving
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenLastCalledWith(doc('after the move'), 1)
    expect(saver.pending).toBe(false)
  })

  it('settles only once writing typed during the last save is saved too', async () => {
    const answers: (() => void)[] = []
    const save = vi.fn((_d: unknown, revision: number) => new Promise<{ revision: number }>((ok) => { answers.push(() => ok({ revision: revision + 1 })) }))
    const saver = new Autosave(1, save)
    saver.changed(doc('A'))
    let settled = false
    const leaving = saver.settle().then(() => { settled = true })
    saver.changed(doc('AB'))
    answers.shift()!()
    await vi.advanceTimersByTimeAsync(0)
    expect(settled).toBe(false)
    expect(save).toHaveBeenCalledTimes(2)
    answers.shift()!()
    await leaving
    expect(save).toHaveBeenLastCalledWith(doc('AB'), 2)
    expect(saver.pending).toBe(false)
  })

  it('never tries again a save refused after it was dropped', async () => {
    let refuse: () => void = () => {}
    const save = vi.fn(() => new Promise<{ revision: number }>((_ok, no) => { refuse = () => no(new ApiError(412, 'Moved')) }))
    const saver = new Autosave(1, save)
    saver.changed(doc('typed'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    // The tab stopped while the save was on its way.
    saver.discard()
    refuse()
    await vi.advanceTimersByTimeAsync(RETRY_AFTER * 3)
    expect(save).toHaveBeenCalledTimes(1)
    expect(saver.pending).toBe(false)
  })

  it('sends writing typed after a save now was asked for, even when a save ahead of it sent that writing first', async () => {
    const answers: (() => void)[] = []
    const save = vi.fn((_d: unknown, revision: number) => new Promise<{ revision: number }>((ok) => { answers.push(() => ok({ revision: revision + 1 })) }))
    const step = async () => { answers.shift()!(); await vi.advanceTimersByTimeAsync(0) }
    const saver = new Autosave(1, save)
    saver.changed(doc('A'))
    void saver.settle()
    // A flush waits its turn behind A, then the save now behind that.
    void saver.flush()
    const now = saver.saveNow(doc('D'))
    saver.changed(doc('X'))
    await step()
    expect(save).toHaveBeenLastCalledWith(doc('X'), 2)
    await step()
    expect(save).toHaveBeenLastCalledWith(doc('D'), 3)
    await step()
    expect(await now).toEqual({ ok: true })
    // D went over X: X goes again, over D.
    expect(save).toHaveBeenLastCalledWith(doc('X'), 4)
    await step()
    expect(saver.pending).toBe(false)
  })

  it('retries a failed save', async () => {
    let fail = true
    const save = vi.fn(async (_d: unknown, revision: number) => {
      if (fail) { fail = false; throw new ApiError(500, 'Down') }
      return { revision: revision + 1 }
    })
    const saver = new Autosave(1, save)
    saver.changed(doc('a'))
    await vi.advanceTimersByTimeAsync(SAVE_AFTER)
    expect(saver.state).toBe('failed')
    await vi.advanceTimersByTimeAsync(RETRY_AFTER)
    expect(save).toHaveBeenCalledTimes(2)
    expect(saver.state).toBe('saved')
  })

  describe('saveNow', () => {
    it('waits for a save already under way and sends with the revision it got', async () => {
      let release: () => void = () => {}
      const save = vi.fn((_d: unknown, revision: number) => new Promise<{ revision: number }>((ok) => { release = () => ok({ revision: revision + 1 }) }))
      const saver = new Autosave(1, save)
      saver.changed(doc('a'))
      await vi.advanceTimersByTimeAsync(SAVE_AFTER)
      const now = saver.saveNow(doc('ab'))
      release()
      await vi.advanceTimersByTimeAsync(0)
      release()
      expect(await now).toEqual({ ok: true })
      expect(save).toHaveBeenLastCalledWith(doc('ab'), 2)
      expect(saver.state).toBe('saved')
    })

    it('says why it could not save, and leaves no pending save behind', async () => {
      const save = vi.fn(async () => { throw new ApiError(413, 'Too big') })
      const saver = new Autosave(1, save)
      expect(await saver.saveNow(doc('a'))).toEqual({ ok: false, status: 413 })
      await vi.advanceTimersByTimeAsync(RETRY_AFTER * 2)
      expect(save).toHaveBeenCalledTimes(1)
      expect(saver.state).toBe('saved')
    })

    it('keeps writing typed while it saves, and sends it after', async () => {
      let release: () => void = () => {}
      const save = vi.fn((_d: unknown, revision: number) => new Promise<{ revision: number }>((ok) => { release = () => ok({ revision: revision + 1 }) }))
      const saver = new Autosave(1, save)
      const now = saver.saveNow(doc('imported'))
      saver.changed(doc('typed meanwhile'))
      release()
      expect(await now).toEqual({ ok: true })
      expect(saver.pending).toBe(true)
      await vi.advanceTimersByTimeAsync(0)
      release()
      await vi.advanceTimersByTimeAsync(0)
      expect(save).toHaveBeenLastCalledWith(doc('typed meanwhile'), 2)
      expect(saver.state).toBe('saved')
    })

    it('keeps writing typed while it waits for an earlier save, and sends it after', async () => {
      let release: () => void = () => {}
      const save = vi.fn((_d: unknown, revision: number) => new Promise<{ revision: number }>((ok) => { release = () => ok({ revision: revision + 1 }) }))
      const saver = new Autosave(1, save)
      saver.changed(doc('title'))
      await vi.advanceTimersByTimeAsync(SAVE_AFTER)
      const now = saver.saveNow(doc('imported'))
      saver.changed(doc('typed meanwhile'))
      release()
      await vi.advanceTimersByTimeAsync(0)
      release()
      expect(await now).toEqual({ ok: true })
      expect(saver.pending).toBe(true)
      await vi.advanceTimersByTimeAsync(0)
      release()
      await vi.advanceTimersByTimeAsync(0)
      expect(save).toHaveBeenLastCalledWith(doc('typed meanwhile'), 3)
      expect(saver.state).toBe('saved')
    })

    it('reports a stale copy as a conflict', async () => {
      const saver = new Autosave(1, async () => { throw new ApiError(409, 'Stale') })
      expect(await saver.saveNow(doc('a'))).toEqual({ ok: false, status: 409 })
      expect(saver.state).toBe('conflict')
    })
  })
})
