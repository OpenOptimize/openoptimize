// Setting your own target for one figure in the Compare view, and putting the ranking pages' back.
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Input } from '@/components/ui/input'
import { ApiError } from '@/lib/api'
import type { Range, TargetChange, TargetId } from '@/lib/targets'

const LABELS: Record<TargetId, string> = { words: 'word goal', subheadings: 'headings range', paragraphs: 'paragraphs range', images: 'images range' }
const MOST = 1_000_000

/** A whole number typed in a field, or null where it is not one. */
const whole = (text: string) => (/^\d+$/.test(text.trim()) ? Number(text) : null)

/**
 * `now` is what applies today, to start from. `isSet` is whether someone set it, so there is
 * something to put back.
 */
export function TargetEdit({ id, now, isSet, save }: { id: TargetId; now: Partial<Range>; isSet: boolean; save: (change: TargetChange) => Promise<void> }) {
  const [editing, setEditing] = useState(false)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const opener = useRef<HTMLButtonElement>(null)
  const first = useRef<HTMLInputElement>(null)
  // The form and the button that puts a range back both go when they have done their work:
  // the keyboard's place returns to the button that stays.
  const returning = useRef(false)
  // Unless the person has gone somewhere else while it saved, where they may be typing.
  const root = useRef<HTMLDivElement>(null)
  const away = useRef(false)
  const error = useId()
  const goal = id === 'words'
  // The button's name starts with the words on it, so it answers to them by voice.
  const opens = isSet ? 'Change' : 'Set your own'

  useEffect(() => {
    if (editing) first.current?.select()
    else if (returning.current && !busy) { returning.current = false; opener.current?.focus() }
  }, [editing, busy])

  useEffect(() => {
    if (!busy) return
    const track = (e: Event) => { away.current = !root.current?.contains(e.target as Node) }
    document.addEventListener('focusin', track)
    document.addEventListener('pointerdown', track)
    return () => {
      document.removeEventListener('focusin', track)
      document.removeEventListener('pointerdown', track)
    }
  }, [busy])

  const open = () => {
    setFrom(String(now.min ?? ''))
    setTo(String(now.max ?? ''))
    setFailed('')
    setEditing(true)
  }
  const close = () => { returning.current = !away.current; setFailed(''); setEditing(false) }
  const cancel = () => { away.current = false; close() }
  const send = async (change: TargetChange) => {
    away.current = false
    setBusy(true)
    setFailed('')
    try {
      await save(change)
      close()
    } catch (err) {
      setFailed(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    } finally {
      setBusy(false)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    const min = whole(from)
    const max = goal ? min : whole(to)
    if (min === null || max === null || max > MOST || (goal && min < 1)) return setFailed(goal ? 'Give a whole number of 1 or more.' : 'Give two whole numbers.')
    if (min > max) return setFailed('A range cannot start above where it ends.')
    void send(id === 'words' ? { words: min } : { [id]: { min, max } })
  }
  const field = (label: string, value: string, set: (v: string) => void, isFirst: boolean) => (
    <label className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground">
      {label}
      <Input
        ref={isFirst ? first : undefined}
        className={`h-8 text-foreground tabular-nums ${goal ? 'w-20 px-2' : 'w-12 px-1.5'}`}
        inputMode="numeric"
        autoComplete="off"
        value={value}
        aria-invalid={Boolean(failed)}
        aria-describedby={failed ? error : undefined}
        onChange={(e) => set(e.target.value)}
      />
    </label>
  )

  return (
    <div ref={root} className="mt-1.5">
      {editing ? (
        <form
          aria-label={`Set your ${LABELS[id]}`}
          className="flex flex-wrap items-center gap-2"
          noValidate
          onSubmit={submit}
          // Escape leaves the form, not the whole view around it.
          onKeyDown={(e) => { if (e.key === 'Escape' && !e.nativeEvent.isComposing) { e.preventDefault(); e.stopPropagation(); cancel() } }}
        >
          {field(goal ? 'Goal' : 'From', from, setFrom, true)}
          {!goal && field('to', to, setTo, false)}
          <button type="submit" className="btn" disabled={busy}>Save</button>
          <button type="button" className="btn" disabled={busy} onClick={cancel}>Cancel</button>
        </form>
      ) : (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px]">
          <button ref={opener} type="button" className="font-medium underline underline-offset-2 hover:text-foreground" aria-label={`${opens} ${LABELS[id]}`} disabled={busy} onClick={open}>{opens}</button>
          {isSet && <button type="button" className="text-left text-muted-foreground underline underline-offset-2 hover:text-foreground" disabled={busy} onClick={() => void send({ [id]: null })}>Use the ranking pages’ range</button>}
        </div>
      )}
      {failed && <p id={error} className="mt-1 text-[12.5px] text-over" role="alert">{failed}</p>}
    </div>
  )
}
