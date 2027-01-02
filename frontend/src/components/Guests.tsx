import { useState } from 'react'
import { api, ApiError } from '@/lib/api'
import type { Guest } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

/** The workspace's guests, each with a switch for whether this brief is given to them. A guest
 * signs in and sees only the briefs given to them, where they can write the draft. */
export function Guests({ briefId }: { briefId: string }) {
  const { data, error, set } = useLoad(() => api.get<Guest[]>(`/briefs/${briefId}/guests`), [briefId])
  const [busy, setBusy] = useState('')
  const [problem, setProblem] = useState('')

  // One change at a time: each answer is the whole list, so an older one arriving last
  // would show a newer change undone.
  const toggle = async (guest: Guest) => {
    if (busy) return
    setBusy(guest.id)
    setProblem('')
    try {
      const path = `/briefs/${briefId}/guests/${guest.id}`
      set(guest.assigned ? await api.delete<Guest[]>(path) : await api.put<Guest[]>(path))
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Couldn’t change the guests. Try again.')
    }
    setBusy('')
  }

  return (
    <section className="grid gap-2" aria-label="Guests">
      <div>
        <h3 className="font-semibold">Guests with a login</h3>
        <p className="text-[12.5px] text-muted-foreground">A guest sees only the briefs given to them, and can write their drafts.</p>
      </div>
      {(error || problem) && <p role="alert" className="rounded-[10px] bg-(--over-bg) px-3 py-2 text-(--over-fg)">{problem || error?.message}</p>}
      {data && data.length === 0 && <p className="text-[12.5px] text-muted-foreground">No one is a guest in this workspace. Invite someone as a guest in Settings → People first.</p>}
      {data && data.length > 0 && (
        <ul className="box divide-y">
          {data.map((g) => (
            <li key={g.id}>
              <label className="flex items-center gap-3 px-3 py-2.5">
                <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={g.assigned} disabled={busy !== ''} onChange={() => void toggle(g)}
                  aria-label={`${g.assigned ? 'Take this brief from' : 'Give this brief to'} ${g.name || g.email}`} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{g.name || g.email}</span>
                  <span className="block truncate text-[12.5px] text-muted-foreground">{g.email}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
