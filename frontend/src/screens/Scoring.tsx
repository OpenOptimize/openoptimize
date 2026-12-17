import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import { blocksFromDoc, credit, K, readiness, score, tablesInDoc, type PMNode } from '@openoptimize/scorer'
import { Minus, Plus } from 'lucide-react'
import { CustomWeightsTag } from '@/components/CustomWeightsTag'
import { ReadinessDial } from '@/components/Readiness'
import { Head } from '@/components/Head'
import { DOCS } from '@/components/Shell'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api } from '@/lib/api'
import { useSession } from '@/lib/session'
import type { BriefFull, BriefPage, ScoreSplit, WorkspaceSettings } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { DEFAULT_SPLIT, isCustomWeights, isDefaultSplit, sameSplit, SCORE_PARTS, shortSplit, splitFromWeights, weightsFromSplit } from '@/lib/weights'

const parts = SCORE_PARTS

const facts = [
  ['Where terms come from', 'Words and phrases that the ranking pages share and that are specific to the topic, compared with everyday English. Brand names and page furniture are dropped.'],
  ['Where weights come from', 'Each term\'s weight, 0.5 to 3.0, blends how many pages use it, how specific it is to the topic, whether pages put it in headings and how close it is to the keyword.'],
  ['Where ranges come from', 'From the pages that use the term: the lower quartile to the second highest, adjusted for page length so one stuffed page cannot skew a range.'],
  ['What is never used', 'No language model, no randomness and no clock. The same brief and the same draft always give the same score, in the browser and on the server.'],
] as const

function Stepper({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <span className="flex flex-none items-center gap-1">
      <button aria-label="Less" className="grid size-7 place-items-center rounded-lg border hover:bg-accent" onClick={() => onChange(Math.max(0, value - 5))}><Minus className="size-3.5" /></button>
      <span className="w-11 text-center font-semibold tabular-nums">{value}%</span>
      <button aria-label="More" className="grid size-7 place-items-center rounded-lg border hover:bg-accent" onClick={() => onChange(Math.min(100, value + 5))}><Plus className="size-3.5" /></button>
    </span>
  )
}

export function Scoring() {
  const { meta } = useSession()
  const { data: settings } = useLoad(() => api.get<WorkspaceSettings>('/settings'), [])
  const workspaceSplit = settings?.score_split ?? DEFAULT_SPLIT
  const [w, setW] = useState<ScoreSplit>(DEFAULT_SPLIT)
  const edited = useRef(false)
  const [pick, setPick] = useState<string | null>(null)
  const { data: briefs } = useLoad(() => api.get<BriefPage>('/briefs?state=ready&page_size=200'), [])
  const ready = useMemo(() => briefs?.items ?? [], [briefs])
  const { data: example } = useLoad(() => (pick ? api.get<BriefFull>(`/briefs/${pick}`) : Promise.resolve(null)), [pick])

  useEffect(() => {
    if (settings && !edited.current) setW(settings.score_split)
  }, [settings])

  useEffect(() => {
    if (!pick && ready[0]) setPick(ready[0].id)
  }, [pick, ready])

  const total = w.coverage + w.usage + w.structure
  const changed = !sameSplit(w, workspaceSplit)
  const result = useMemo(() => {
    if (!example?.data || total === 0) return null
    return score({ ...example.data, weights: weightsFromSplit(w) }, blocksFromDoc(example.draft.doc as PMNode), { title: example.draft.seo_title, description: example.draft.description })
  }, [example, w, total])
  // Worked out on its own, from the same draft: the split above never touches it.
  const aiReady = useMemo(() => {
    if (!example?.data) return null
    const doc = example.draft.doc as PMNode
    return readiness(example.data, blocksFromDoc(doc), { title: example.draft.seo_title, description: example.draft.description }, tablesInDoc(doc))
  }, [example])
  // The checks as they read for any draft, so the recipe shows before a brief is built.
  const aiChecks = aiReady?.checks ?? readiness({ checks: [] }, []).checks
  const lines = parts.map((p) => ({ ...p, share: result?.[p.id] ?? 0, points: ((result?.[p.id] ?? 0) * w[p.id] * 100) / (total || 1) }))
  const sample = 4
  const briefSplit = example?.data ? splitFromWeights(example.data.weights) : null
  const update = (next: ScoreSplit) => {
    edited.current = true
    setW(next)
  }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Scoring" sub="Every score in OpenOptimize is worked out the same way. This is the whole recipe.">
        <a className="btn" href={DOCS} target="_blank" rel="noreferrer">Read the full method</a>
      </Head>
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_380px] gap-8 overflow-y-auto px-6 pb-10 max-lg:grid-cols-1 max-lg:gap-6 max-sm:px-4 max-sm:pb-8">
        <div className="min-w-0 max-w-[720px]">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-semibold">What makes up a score</h2>
            <span className="tag h-[22px]! px-2! text-[11.5px]!" data-status={total === 100 ? 'ok' : 'over'}>{total === 100 ? 'Adds up to 100' : `Adds up to ${total}, needs 100`}</span>
          </div>
          <div className="mt-3 flex h-2.5 gap-0.5 overflow-hidden rounded-full">
            {parts.map((p) => <span key={p.id} className="bg-foreground transition-[flex-grow] duration-200" style={{ flexGrow: w[p.id], opacity: p.shade }} />)}
          </div>
          <div className="box mt-4 divide-y">
            {parts.map((p) => (
              <div key={p.id} className="flex items-center gap-4 px-4 py-3.5 max-sm:flex-wrap max-sm:gap-x-3 max-sm:gap-y-2 max-sm:px-3.5">
                <i className="size-2.5 flex-none rounded-full bg-foreground" style={{ opacity: p.shade }} />
                <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-22px)]"><div className="font-medium">{p.name}</div><p className="text-muted-foreground">{p.text}</p></div>
                <div className="max-sm:ml-[22px]"><Stepper value={w[p.id]} onChange={(v) => update({ ...w, [p.id]: v })} /></div>
              </div>
            ))}
          </div>
          <p className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[12.5px] text-muted-foreground">
            <span>
              Changing a weight here recalculates the worked example only.{' '}
              {isDefaultSplit(workspaceSplit)
                ? 'This workspace uses the default split (65, 10 and 25).'
                : `Starting from this workspace's split (${workspaceSplit.coverage}, ${workspaceSplit.usage} and ${workspaceSplit.structure}).`}{' '}
              <Link to="/settings" className="underline underline-offset-2 hover:text-foreground">Workspace settings</Link>.
            </span>
            {changed && <button className="btn ml-auto h-7!" onClick={() => { edited.current = false; setW(workspaceSplit) }}>Reset</button>}
          </p>

          <h2 className="mt-8 font-semibold">How one term earns coverage</h2>
          <div className="box mt-3 px-4 py-3.5 max-sm:px-3.5">
            <p className="text-muted-foreground">Credit rises quickly with the first uses and is full once the draft reaches the bottom of the term's range. For a term whose range starts at {sample}:</p>
            <div tabIndex={0} role="region" aria-label="Coverage credit by uses" className="mt-3 overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
              <table className="w-full tabular-nums">
                <thead><tr className="text-left text-[12.5px] text-muted-foreground"><th className="pr-2 font-normal">Uses in the draft</th>{Array.from({ length: sample + 1 }, (_, n) => <th key={n} className="w-14 min-w-10 text-right font-normal">{n}</th>)}</tr></thead>
                <tbody><tr className="h-8"><td className="pr-2">Credit</td>{Array.from({ length: sample + 1 }, (_, n) => <td key={n} className="text-right font-semibold">{Math.round(credit(n, sample) * 100)}%</td>)}</tr></tbody>
              </table>
            </div>
            <p className="mt-2 break-words font-mono text-[12px] text-muted-foreground">credit = (uses ÷ (uses + {K})) ÷ (min ÷ (min + {K})), capped at 1</p>
          </div>

          <h2 className="mt-8 font-semibold">AI search readiness</h2>
          <p className="mt-1 text-muted-foreground">A second dial beside the score, out of 100. It never changes the score. Each check is plain rules, worth the points shown when it passes.</p>
          <div className="box mt-3 divide-y">
            {aiChecks.map((c) => (
              <div key={c.id} className="flex items-start gap-4 px-4 py-3.5 max-sm:px-3.5">
                <div className="min-w-0 flex-1"><div className="font-medium">{c.name}</div><p className="text-muted-foreground">{c.about}</p></div>
                <span className="tag flex-none"><b>{c.weight}</b> points</span>
              </div>
            ))}
          </div>

          <h2 className="mt-8 font-semibold">The rest of the recipe</h2>
          <div className="box mt-3 divide-y">
            {facts.map(([name, text]) => (
              <div key={name} className="px-4 py-3.5 max-sm:px-3.5"><div className="font-medium">{name}</div><p className="text-muted-foreground">{text}</p></div>
            ))}
            <div className="flex items-center gap-4 px-4 py-3.5 max-sm:flex-wrap max-sm:gap-2 max-sm:px-3.5">
              <div className="min-w-0 flex-1 max-sm:basis-full"><div className="font-medium">Versions</div><p className="text-muted-foreground">A change to term selection or scoring always changes one of these, so an old score can be traced to the rules that made it.</p></div>
              <span className="tag">Builder <b>{meta?.builder ?? '…'}</b></span>
              <span className="tag">Scorer <b>{meta?.scorer ?? '…'}</b></span>
            </div>
          </div>
        </div>

        <aside className="min-w-0">
          <div className="sticky top-0 rounded-xl bg-muted p-5 max-lg:static max-sm:p-4">
            <h2 className="font-semibold">Worked example</h2>
            {ready.length === 0 ? <p className="mt-1 text-muted-foreground">Build a brief and its draft is worked through here.</p> : (
              <>
                <div className="mt-2">
                  <Select value={pick} onValueChange={(v) => setPick(v)} items={ready.map((b) => ({ value: b.id, label: b.title || b.keyword }))}>
                    <SelectTrigger aria-label="Brief" className="h-8 w-full bg-(--panel) text-[13.5px] font-medium"><SelectValue /></SelectTrigger>
                    <SelectContent>{ready.map((b) => <SelectItem key={b.id} value={b.id}>{b.title || b.keyword}</SelectItem>)}</SelectContent>
                  </Select>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-muted-foreground">
                  <span>As the draft stands now.</span>
                  {result && isCustomWeights(result.weights) && <CustomWeightsTag weights={result.weights} />}
                </div>
                {briefSplit && example?.data && isCustomWeights(example.data.weights) && !sameSplit(briefSplit, w) && (
                  <p className="mt-1 text-[12px] text-muted-foreground">This brief was built with custom weights ({shortSplit(briefSplit)}).</p>
                )}
                <table className="mt-3 w-full tabular-nums">
                  <tbody>
                    {lines.map((l) => (
                      <tr key={l.id} className="h-9">
                        <td>{l.name}</td>
                        <td className="whitespace-nowrap text-right text-muted-foreground">{Math.round(l.share * 100)}% of {w[l.id]}</td>
                        <td className="w-16 whitespace-nowrap text-right font-semibold">{l.points.toFixed(1)}</td>
                      </tr>
                    ))}
                    <tr className="h-12 border-t">
                      <td className="font-semibold">Score</td>
                      <td className="whitespace-nowrap text-right text-muted-foreground">target {example?.target ?? 80}</td>
                      <td className="whitespace-nowrap text-right text-[22px] font-bold tracking-[-0.03em]">{result ? result.score : '–'}</td>
                    </tr>
                  </tbody>
                </table>
                <div className="relative mt-2 h-2 rounded-full bg-track">
                  <div className="h-full rounded-full bg-foreground transition-[width] duration-200" style={{ width: `${result?.score ?? 0}%` }} />
                  <div className="absolute -top-1 h-4 w-[3px] rounded-full bg-(--brand)" style={{ left: `calc(${example?.target ?? 80}% - 1.5px)` }} />
                </div>
                {aiReady && (
                  <div className="mt-5 border-t pt-4">
                    <div className="flex items-center gap-2.5">
                      <ReadinessDial value={aiReady.score} />
                      <span className="font-semibold">AI search readiness</span>
                      <span className="ml-auto text-[22px] font-bold tracking-[-0.03em] tabular-nums">{aiReady.score}</span>
                    </div>
                    <ul className="ev-checks">
                      {aiReady.checks.map((c) => <li key={c.id} data-pass={c.pass}><span className="ev-dot" /><span className="min-w-0 flex-1">{c.name}</span><span className="tabular-nums">{c.pass ? c.weight : 0} of {c.weight}</span></li>)}
                    </ul>
                  </div>
                )}
                <p className="mt-4 text-[12.5px] text-muted-foreground">Writers see the same working when they click a score in the editor.</p>
              </>
            )}
          </div>
        </aside>
      </div>
    </div>
  )
}
