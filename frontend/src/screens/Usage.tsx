import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Head, Notice } from '@/components/Head'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { monthName, usd } from '@/lib/format'
import type { Cost, Usage as UsageData } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const primary = 'flex h-8 flex-none items-center whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

/** What each kind of paid call cost, in a line. */
function Split({ cost }: { cost: Cost }) {
  return (
    <span className="text-muted-foreground">
      Search {usd(cost.kinds.search)} · AI answers {usd(cost.kinds.answers)} · Pages {usd(cost.kinds.pages)}
    </span>
  )
}

function Calls({ cost }: { cost: Cost }) {
  return <>{cost.calls} {cost.calls === 1 ? 'call' : 'calls'}{cost.cached ? `, ${cost.cached} saved` : ''}</>
}

function Rows({ title, empty, rows }: { title: string; empty: string; rows: { key: string; label: ReactNode; cost: Cost }[] }) {
  return (
    <section aria-label={title} className="mt-6">
      <h2 className="mb-2 font-semibold">{title}</h2>
      {rows.length === 0
        ? <p className="text-muted-foreground">{empty}</p>
        : <ul className="divide-y rounded-[12px] border">
          {rows.map((r) => (
            // Wraps by the room the row has: beside the Settings list a tablet leaves little, and a
            // label is never cut short, since two tokens can differ only at the end of their names.
            <li key={r.key} className="flex flex-wrap items-start gap-x-4 gap-y-1 px-3.5 py-2.5">
              <div className="min-w-0 flex-[1_1_14rem]">
                <div className="font-medium wrap-break-word">{r.label}</div>
                <div className="text-[12.5px]"><Split cost={r.cost} /></div>
              </div>
              <div className="flex-none text-right">
                <div className="font-semibold tabular-nums">{usd(r.cost.total)}</div>
                <div className="text-[12.5px] text-muted-foreground"><Calls cost={r.cost} /></div>
              </div>
            </li>
          ))}
        </ul>}
    </section>
  )
}

function BudgetForm({ data, onSaved }: { data: UsageData; onSaved: () => void }) {
  const [value, setValue] = useState(data.budget.usd === null ? '' : String(data.budget.usd))
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ tone: 'low' | 'over'; text: string } | null>(null)
  useEffect(() => setValue(data.budget.usd === null ? '' : String(data.budget.usd)), [data.budget.usd])

  const save = async (usdValue: number | null) => {
    setBusy(true)
    setSaid(null)
    try {
      const budget = await api.put<UsageData['budget']>('/usage/budget', { workspace: data.workspace_id, usd: usdValue })
      onSaved()
      setSaid({ tone: 'low', text: budget.usd === null ? 'Budget turned off.' : `Budget set to ${usd(budget.usd)} a month.` })
    } catch (err) {
      setSaid({ tone: 'over', text: err instanceof ApiError ? err.message : 'Something went wrong. Try again.' })
    }
    setBusy(false)
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    const n = Number(value)
    if (value.trim() === '' || !Number.isFinite(n) || n < 0) {
      setSaid({ tone: 'over', text: 'Enter an amount in US dollars, such as 50.' })
      return
    }
    void save(Math.round(n * 100) / 100)
  }

  return (
    <form onSubmit={submit} className="grid gap-2" aria-label="Monthly budget">
      <label className="grid gap-1.5">
        <span className="font-medium">Monthly budget (US dollars)</span>
        <span className="flex flex-wrap items-center gap-2">
          <Input inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} placeholder="No budget" className="h-9 w-40" />
          <button disabled={busy} className={primary}>Save</button>
          {data.budget.usd !== null && <button type="button" disabled={busy} className="btn" onClick={() => void save(null)}>Turn off</button>}
        </span>
      </label>
      <p className="text-[12.5px] text-muted-foreground">Off by default. Before a build, an import or reading a site's pages that could take the month over it, people see the estimate and only an owner or admin can go ahead. Nothing is stopped part way.</p>
      {said && <Notice tone={said.tone}>{said.text}</Notice>}
    </form>
  )
}

export function Usage() {
  const [month, setMonth] = useState('')
  const { data, error, loading, reload } = useLoad(() => api.get<UsageData>(`/usage${month ? `?month=${month}` : ''}`), [month])

  const months = data ? [data.current_month, ...data.months.map((m) => m.month).filter((m) => m !== data.current_month)] : []
  if (data && !months.includes(data.month)) months.push(data.month)
  const current = data && data.month === data.current_month

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Usage and budget" sub="What searches, AI answers and page fetches have cost, in US dollars. Saved results cost nothing.">
        {data && months.length > 1 && (
          <select aria-label="Month" value={data.month} onChange={(e) => setMonth(e.target.value)} className="h-8 rounded-[10px] border bg-background px-2.5">
            {months.map((m) => <option key={m} value={m}>{monthName(m)}</option>)}
          </select>
        )}
      </Head>
      <div tabIndex={0} role="region" aria-label="Usage details" className="min-h-0 flex-1 overflow-y-auto px-6 pb-10 outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring max-sm:px-4 max-sm:pb-8">
        <div className="max-w-[760px]">
          {error && <Notice tone={error.status === 403 ? 'low' : 'over'}>{error.status === 403 ? 'Only an owner or admin can see usage and set the budget.' : error.message}</Notice>}
          {!data && loading && !error && <p className="text-muted-foreground">Loading…</p>}
          {data && <>
            <section aria-label="Month so far" className="grid gap-3 rounded-[12px] border p-4 sm:grid-cols-[1fr_auto]">
              <div>
                <div className="text-[12.5px] text-muted-foreground">{current ? `${monthName(data.month)} so far` : monthName(data.month)}</div>
                <div className="text-[26px] font-bold tabular-nums tracking-[-0.02em]">{usd(data.total.total)}</div>
                <div className="text-[12.5px]"><Split cost={data.total} /></div>
                <div className="text-[12.5px] text-muted-foreground"><Calls cost={data.total} /></div>
                {data.google_units > 0 && (
                  <div className="mt-1 text-[12.5px] text-muted-foreground">
                    Google language data: {data.google_units.toLocaleString('en-AU')} {data.google_units === 1 ? 'unit' : 'units'} of 1,000 characters. Google does not report the cost, so it is not in these totals or the budget.
                  </div>
                )}
              </div>
              {data.budget.usd !== null && (
                <div className="text-right max-sm:text-left">
                  <div className="text-[12.5px] text-muted-foreground">Monthly budget</div>
                  <div className="font-semibold tabular-nums">{usd(data.budget.usd)}</div>
                  <div className={`text-[12.5px] tabular-nums ${data.budget.left !== null && data.budget.left < 0 ? 'text-(--over-fg)' : 'text-muted-foreground'}`}>
                    {data.budget.left !== null && data.budget.left < 0 ? `${usd(-data.budget.left)} over this month` : `${usd(data.budget.left ?? 0)} left this month`}
                  </div>
                </div>
              )}
            </section>

            {/* Asked for again rather than patched: the month may have changed while the save was on its way. */}
            {data.can_manage_budget && <div className="mt-6"><BudgetForm data={data} onSaved={() => void reload()} /></div>}

            <Rows title="By brief" empty="Nothing spent on briefs." rows={data.briefs.map((b) => ({
              key: b.brief_id ?? 'none',
              label: b.exists && b.brief_id ? <Link to={`/briefs/${b.brief_id}`} className="hover:underline">{b.label}</Link> : <>{b.label}{b.brief_id && <span className="font-normal text-muted-foreground"> (deleted)</span>}</>,
              cost: b,
            }))} />
            <Rows title="By person" empty="Nothing spent." rows={data.people.map((p) => ({ key: `${p.user_id}-${p.token_id}`, label: p.label, cost: p }))} />

            {data.months.length > 0 && (
              <section aria-label="Earlier months" className="mt-6">
                <h2 className="mb-2 font-semibold">Earlier months</h2>
                <ul className="divide-y rounded-[12px] border">
                  {data.months.map((m) => (
                    <li key={m.month} className="flex items-center justify-between px-3.5 py-2.5">
                      <button className="hover:underline" onClick={() => setMonth(m.month)}>{monthName(m.month)}</button>
                      <span className="font-semibold tabular-nums">{usd(m.total)}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>}
        </div>
      </div>
    </div>
  )
}
