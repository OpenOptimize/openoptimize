// Which of a few pages was first on each day: a lane for each page, filled in on the days it was, and one for
// all the others when one of those was. See decision 0152.
import { plusDays } from '@/lib/days'
import { stretchesOf } from '@/lib/reports'
import { dayName, daysName, shortAddress } from '@/lib/sites'
import type { ReportTurns, Site } from '@/lib/types'

export function PagesLed({ site, turns }: { site: Site; turns: ReportTurns }) {
  const shown = turns.led.filter((n) => n !== null).length
  if (!shown) return null
  const last = plusDays(turns.start, turns.led.length - 1)
  const lanes = [...turns.addresses, ...(turns.led.includes(turns.addresses.length) ? [''] : [])]
  const days = ([from, to]: [number, number]) => daysName(plusDays(turns.start, from), plusDays(turns.start, to))
  return (
    <section>
      <h3 className="mb-2 font-medium">Which page led each day</h3>
      <ul className="space-y-2.5">
        {lanes.map((address, n) => {
          const runs = stretchesOf(turns.led, n)
          const led = runs.reduce((sum, [from, to]) => sum + to - from + 1, 0)
          return (
            <li key={address}>
              <p className="flex items-baseline gap-3">
                {address ? (
                  <a href={address} target="_blank" rel="noreferrer" title={address} className="min-w-0 flex-1 truncate hover:underline">{shortAddress(address, site.home)}</a>
                ) : <span className="min-w-0 flex-1">Other pages</span>}
                <span className="flex-none text-[12.5px] tabular-nums text-muted-foreground">{led} of {shown} {shown === 1 ? 'day' : 'days'}</span>
              </p>
              <p className="sr-only">{runs.map(days).join(', ')}</p>
              <div aria-hidden className="relative mt-1 h-3 overflow-hidden rounded-[3px] bg-track">
                {runs.map(([from, to]) => (
                  <span
                    key={from}
                    title={days([from, to])}
                    className="absolute inset-y-0 min-w-px bg-foreground"
                    style={{ left: `${(from / turns.led.length) * 100}%`, width: `${((to - from + 1) / turns.led.length) * 100}%` }}
                  />
                ))}
              </div>
            </li>
          )
        })}
      </ul>
      <p className="mt-1.5 flex justify-between text-[12px] text-muted-foreground"><span>{dayName(turns.start, true)}</span><span>{dayName(last, true)}</span></p>
    </section>
  )
}
