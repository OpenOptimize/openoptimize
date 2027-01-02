// A report's link sent by email every week or month (decision 0234).
import { useId } from 'react'
import { Notice } from '@/components/Head'
import { dayName, plural } from '@/lib/sites'
import type { LinkEmail } from '@/lib/types'
import { Tick } from './AboutFields'
import { Pick } from './bits'

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

export type Emailing = { on: boolean; to: string; every: LinkEmail['every']; day: number }

// Google's figures are two to three days late, so a month is whole by the 4th.
export const emailOf = (was: LinkEmail | null | undefined): Emailing =>
  ({ on: !!was && was.to.length > 0, to: was?.to.join(', ') ?? '', every: was?.every ?? 'month', day: was?.day ?? 4 })

export const addresses = (to: string) => to.split(/[\s,;]+/).filter(Boolean)

/** What is sent to the server: null for no emails. */
export const emailed = ({ on, to, every, day }: Emailing) => (on ? { to: addresses(to), every, day } : null)

export function EmailFields({ value, set, why, was }: { value: Emailing; set: (next: Emailing) => void; why: string; was?: LinkEmail | null }) {
  const hint = useId()
  if (why && !was) return <p className="text-[12.5px] text-muted-foreground">{why} It could send this link on a schedule.</p>
  const every = (next: string) => set({ ...value, every: next as Emailing['every'], day: next === 'week' ? 1 : 4 })
  return (
    <div className="grid gap-2">
      <Tick on={value.on} set={(on) => set({ ...value, on })}>Email it on a schedule</Tick>
      {value.on && (
        <>
          <label className="grid gap-1.5">
            <span>To</span>
            <textarea rows={2} value={value.to} aria-describedby={hint} onChange={(e) => set({ ...value, to: e.target.value })} placeholder="kim@example.com, alex@example.com" className="w-full rounded-lg border bg-transparent px-2.5 py-2 outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50" />
          </label>
          <div className="grid gap-2 sm:grid-cols-2">
            <Pick label="How often" value={value.every} set={every} options={[['week', 'Every week'], ['month', 'Every month']]} />
            <Pick
              label="On" value={String(value.day)} set={(day) => set({ ...value, day: Number(day) })}
              options={value.every === 'week' ? WEEKDAYS.map((name, n): [string, string] => [String(n + 1), name]) : Array.from({ length: 28 }, (_, n): [string, string] => [String(n + 1), `Day ${n + 1}`])}
            />
          </div>
          <p id={hint} className="text-[12.5px] text-muted-foreground">Up to 10 people. Each gets the link, not the figures, and can stop the emails.</p>
        </>
      )}
      {was && value.on && was.to.length > 0 && <p className="text-[12.5px] text-muted-foreground">Next on {dayName(was.next_on, true)}.{was.stopped > 0 && ` ${plural(was.stopped, 'person', 'people')} asked not to get them.`}</p>}
      {was?.trouble && <Notice tone="over">{was.trouble}</Notice>}
    </div>
  )
}
