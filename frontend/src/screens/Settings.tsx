import { useEffect, useState, type FormEvent } from 'react'
import { Minus, Plus } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { Sites } from '@/components/Sites'
import { WorkspaceData } from '@/components/WorkspaceData'
import { api, ApiError } from '@/lib/api'
import type { ScoreSplit, WorkspaceSettings } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useSignedIn } from '@/lib/session'
import { useTitle } from '@/lib/page'
import { DEFAULT_SPLIT, isDefaultSplit, matchingPreset, sameSplit, SCORE_PARTS, SCORE_PRESETS, shortSplit } from '@/lib/weights'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

function clamp(n: number): number {
  return Math.max(0, Math.min(100, Math.round(n)))
}

function WeightControl({ label, value, onChange, disabled }: { label: string; value: number; onChange: (v: number) => void; disabled?: boolean }) {
  return (
    <span className="flex flex-none items-center gap-1">
      <button
        type="button"
        disabled={disabled || value <= 0}
        aria-label={`Decrease ${label}`}
        className="grid size-7 place-items-center rounded-lg border hover:bg-accent disabled:opacity-40"
        onClick={() => onChange(clamp(value - 5))}
      >
        <Minus className="size-3.5" />
      </button>
      <label className="flex items-center">
        <input
          type="number"
          inputMode="numeric"
          min={0}
          max={100}
          step={1}
          disabled={disabled}
          aria-label={`${label} weight`}
          value={value}
          onChange={(e) => {
            const raw = e.target.value
            onChange(raw === '' ? 0 : clamp(Number(raw)))
          }}
          className="h-7 w-12 rounded-lg border bg-transparent px-1 text-center font-semibold tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
        />
        <span className="ml-1 text-muted-foreground">%</span>
      </label>
      <button
        type="button"
        disabled={disabled || value >= 100}
        aria-label={`Increase ${label}`}
        className="grid size-7 place-items-center rounded-lg border hover:bg-accent disabled:opacity-40"
        onClick={() => onChange(clamp(value + 5))}
      >
        <Plus className="size-3.5" />
      </button>
    </span>
  )
}

export function Settings() {
  const { data, error, loading, set } = useLoad(() => api.get<WorkspaceSettings>('/settings'), [])
  const signedIn = useSignedIn()?.workspace
  const [split, setSplit] = useState<ScoreSplit>(DEFAULT_SPLIT)
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ tone: 'low' | 'over'; text: string } | null>(null)

  useEffect(() => {
    if (data) setSplit(data.score_split)
  }, [data])

  useTitle('Settings')

  const manage = data?.can_manage ?? false
  const saved = data?.score_split ?? DEFAULT_SPLIT
  const total = split.coverage + split.usage + split.structure
  const dirty = Boolean(data) && !sameSplit(split, saved)
  const activePreset = matchingPreset(split)

  const choose = (next: ScoreSplit) => {
    setSplit(next)
    setSaid(null)
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!manage || busy || total !== 100) return
    setBusy(true)
    setSaid(null)
    try {
      const updated = await api.put<WorkspaceSettings>('/settings', { score_split: split })
      set(updated)
      setSplit(updated.score_split)
      setSaid({ tone: 'low', text: 'Score split saved. New and rebuilt briefs will use it.' })
    } catch (err) {
      setSaid({ tone: 'over', text: err instanceof ApiError ? err.message : 'Something went wrong. Try again.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head
        title="Settings"
        sub={manage ? 'Workspace defaults for new and rebuilt briefs.' : 'Workspace defaults for new and rebuilt briefs. Only an owner or admin can change these.'}
      />
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-10 max-sm:px-4 max-sm:pb-8">
        <div className="max-w-[720px]">
          {error && <div className="mb-4"><Notice tone="over">{error.message}</Notice></div>}
          {!data && loading ? (
            <p className="py-10 text-muted-foreground">Loading…</p>
          ) : data && (
            <form onSubmit={(e) => void submit(e)}>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-semibold">Score split</h2>
                <span className="tag h-[22px]! px-2! text-[11.5px]!" data-status={total === 100 ? 'ok' : 'over'}>
                  {total === 100 ? 'Adds up to 100' : `Adds up to ${total}, needs 100`}
                </span>
              </div>
              <p className="mt-1 text-muted-foreground">
                Choose how the 100 points are split between coverage, usage and structure. New and rebuilt briefs store this split at build time; existing briefs keep the split they were built with.
              </p>

              <div className="mt-4 flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-track">
                {SCORE_PARTS.map((p) => (
                  <span
                    key={p.id}
                    className="bg-foreground transition-[flex-grow] duration-200"
                    style={{ flexGrow: split[p.id], opacity: p.shade }}
                  />
                ))}
              </div>

              <div className="mt-5">
                <div className="text-[12.5px] font-medium text-muted-foreground">Presets</div>
                <div className="mt-2 grid grid-cols-2 gap-2 max-sm:grid-cols-1" role="group" aria-label="Score split presets">
                  {SCORE_PRESETS.map((preset) => {
                    const selected = activePreset?.id === preset.id
                    return (
                      <button
                        key={preset.id}
                        type="button"
                        disabled={!manage || busy}
                        aria-pressed={selected}
                        onClick={() => choose(preset.split)}
                        className={`box flex flex-col gap-0.5 px-3.5 py-2.5 text-left transition-colors disabled:opacity-70 ${selected ? 'bg-muted ring-1 ring-foreground/25' : 'hover:bg-muted/60'}`}
                      >
                        <span className="flex items-center justify-between gap-2">
                          <span className="font-medium">{preset.name}</span>
                          <span className="font-mono text-[12px] tabular-nums text-muted-foreground">{shortSplit(preset.split)}</span>
                        </span>
                        <span className="text-[12.5px] text-muted-foreground">{preset.note}</span>
                      </button>
                    )
                  })}
                </div>
              </div>

              <div className="box mt-4 divide-y">
                {SCORE_PARTS.map((p) => (
                  <div key={p.id} className="flex items-center gap-4 px-4 py-3.5 max-sm:flex-wrap max-sm:gap-x-3 max-sm:gap-y-2 max-sm:px-3.5">
                    <i className="size-2.5 flex-none rounded-full bg-foreground" style={{ opacity: p.shade }} />
                    <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-22px)]">
                      <div className="font-medium">{p.name}</div>
                      <p className="text-muted-foreground">{p.text}</p>
                    </div>
                    <div className="max-sm:ml-[22px]">
                      {manage ? (
                        <WeightControl label={p.name} value={split[p.id]} disabled={busy} onChange={(v) => choose({ ...split, [p.id]: v })} />
                      ) : (
                        <span className="font-semibold tabular-nums">{split[p.id]}%</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              <p className="mt-2.5 text-[12.5px] text-muted-foreground">
                Briefs built with a split other than 65, 10 and 25 are marked <strong>Custom weights</strong> wherever their score is shown.
              </p>

              {manage ? (
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <button type="submit" className={primary} disabled={busy || total !== 100 || !dirty}>
                    {busy ? 'Saving…' : 'Save changes'}
                  </button>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || isDefaultSplit(split)}
                    onClick={() => choose(data.default_score_split)}
                  >
                    Reset to defaults
                  </button>
                </div>
              ) : (
                <p className="mt-4 text-[12.5px] text-muted-foreground">Only an owner or admin can change the workspace score split.</p>
              )}

              {said && <div className="mt-4"><Notice tone={said.tone}>{said.text}</Notice></div>}
            </form>
          )}
          {data && <Sites />}
          {manage && <WorkspaceData signedIn={signedIn} />}
        </div>
      </div>
    </div>
  )
}
