import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { aiScore, blocksFromDoc, credit, K, readiness, score, type PMNode } from '@openoptimize/scorer'
import { Head } from '@/components/Head'
import { DOCS } from '@/components/Shell'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api } from '@/lib/api'
import { useCan, useSession } from '@/lib/session'
import type { BriefFull, BriefPage, ScoreSplit, WorkspaceSettings } from '@/lib/types'
import { aiInputOf, choicesOf } from '@/lib/ai-score'
import { useLoad } from '@/lib/useLoad'
import { AI_PARTS, DEFAULT_AI_SPLIT, DEFAULT_SPLIT, isDefaultSplit, sameSplit, SCORE_PARTS, shortSplit, splitFromWeights } from '@/lib/weights'

const parts = SCORE_PARTS

const facts = [
  ['Where terms come from', 'Words and phrases that the ranking pages share and that are specific to the topic, compared with everyday English. Brand names and page furniture are dropped.'],
  ['Where weights come from', 'Each term\'s weight, 0.5 to 3.0, comes from TF-IDF: how often the ranking pages use it, against how rare it is in everyday English. Target keywords and terms you add count for at least 2.0.'],
  ['Where ranges come from', 'From the pages that use the term: the lower quartile to the second highest, adjusted for page length so one stuffed page cannot skew a range.'],
  ['What is never used', 'No language model, no randomness and no clock in the content score. The same brief and the same draft always give the same score, in the browser and on the server.'],
] as const

/**
 * How every score is worked out, for reading only: the split is changed in Settings → Scoring
 * by those who can (decision 0038). The worked example scores a draft exactly as the editor does,
 * with the split its brief was built with.
 */
export function HowScoresWork() {
  const { meta } = useSession()
  const can = useCan()
  const canChange = can('manage')
  // A guest cannot read the workspace's settings, so is never told a split it may not use.
  const seesAll = can('see_all')
  const { data: settings, error: settingsError } = useLoad(() => (seesAll ? api.get<WorkspaceSettings>('/settings') : Promise.resolve(null)), [seesAll])
  const w = settings?.score_split ?? DEFAULT_SPLIT
  // No numbers until the workspace's own split is in: never the default shown as if it were theirs.
  const pending = seesAll && !settings && !settingsError
  const [pick, setPick] = useState<string | null>(null)
  const { data: briefs } = useLoad(() => api.get<BriefPage>('/briefs?state=ready&page_size=200'), [])
  const ready = useMemo(() => briefs?.items ?? [], [briefs])
  useEffect(() => {
    if (!pick && ready[0]) setPick(ready[0].id)
  }, [pick, ready])

  // The checks as they read for any draft, so the recipe shows before a brief is built.
  const aiChecks = readiness({ checks: [] }, []).checks
  const aiSplit = settings?.ai_score_split ?? DEFAULT_AI_SPLIT
  const sample = 4

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="How scores work" sub="Every score in OpenOptimize is worked out the same way. This is the whole recipe.">
        <a className="btn" href={DOCS} target="_blank" rel="noreferrer">Read the full method</a>
      </Head>
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_380px] gap-8 overflow-y-auto px-6 pb-10 max-lg:grid-cols-1 max-lg:gap-6 max-sm:px-4 max-sm:pb-8">
        <div className="min-w-0 max-w-[720px]">
          <h2 className="font-semibold">What makes up a score</h2>
          <div className="mt-3 flex h-2.5 gap-0.5 overflow-hidden rounded-full">
            {!pending && parts.map((p) => <span key={p.id} className="bg-foreground transition-[flex-grow] duration-200" style={{ flexGrow: w[p.id], opacity: p.shade }} />)}
          </div>
          <div className="box mt-4 divide-y">
            {parts.map((p) => (
              <div key={p.id} className="flex items-center gap-4 px-4 py-3.5 max-sm:flex-wrap max-sm:gap-x-3 max-sm:gap-y-2 max-sm:px-3.5">
                <i className="size-2.5 flex-none rounded-full bg-foreground" style={{ opacity: p.shade }} />
                <div className="min-w-0 flex-1 max-sm:basis-[calc(100%-22px)]"><div className="font-medium">{p.name}</div><p className="text-muted-foreground">{p.text}</p></div>
                <div className="font-semibold tabular-nums max-sm:ml-[22px]">{pending ? '–' : `${w[p.id]}%`}</div>
              </div>
            ))}
          </div>
          {!seesAll ? (
            <p className="mt-2.5 text-[12.5px] text-muted-foreground">These are the default shares. Each brief's Explain panel gives the split its score uses.</p>
          ) : <p className="mt-2.5 text-[12.5px] text-muted-foreground">
            {/* Never claim the workspace's split before it has loaded. */}
            {!settings
              ? settingsError ? "This workspace's split could not be loaded, so the default (65, 10 and 25) is shown." : ''
              : isDefaultSplit(w)
                ? 'This workspace uses the default split: 65, 10 and 25.'
                : `This workspace uses its own split: ${w.coverage}, ${w.usage} and ${w.structure}.`}{' '}
            {settings && <>New and rebuilt briefs use it; a brief keeps the split it was built with.{' '}</>}
            {canChange && <Link to="/settings/scoring" className="underline underline-offset-2 hover:text-foreground">Change</Link>}
          </p>}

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

          <h2 className="mt-8 font-semibold">AI search score</h2>
          <p className="mt-1 text-muted-foreground">A second score out of 100, kept apart from the one above. It says how much of what AI answers say is in the draft, and how easy the draft is to read and quote. It does not promise a ranking or a citation.</p>
          <div className="box mt-3 divide-y">
            {AI_PARTS.map((p) => (
              <div key={p.id} className="flex items-center gap-4 px-4 py-3.5 max-sm:px-3.5">
                <div className="min-w-0 flex-1"><div className="font-medium">{p.name}</div><p className="text-muted-foreground">{p.text}</p></div>
                <div className="font-semibold tabular-nums">{pending ? '–' : `${aiSplit[p.id]}%`}</div>
              </div>
            ))}
          </div>
          <p className="mt-2.5 text-[12.5px] text-muted-foreground">When someone presses Check, a small language model ticks the facts the draft covers. It never gives a number: fixed rules turn the ticks into points, and the writer can change any tick. The other two parts are fixed rules, and follow the draft as it is written.</p>

          <h2 className="mt-8 font-semibold">AI search tips</h2>
          <p className="mt-1 text-muted-foreground">Good practice shown under the AI search score. They earn no points.</p>
          <div className="box mt-3 divide-y">
            {aiChecks.map((c) => (
              <div key={c.id} className="flex items-start gap-4 px-4 py-3.5 max-sm:px-3.5">
                <div className="min-w-0 flex-1"><div className="font-medium">{c.name}</div><p className="text-muted-foreground">{c.about}</p></div>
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
                {pick && <WorkedExample key={pick} id={pick} workspace={settings ? w : null} />}
              </>
            )}
          </div>
        </aside>
      </div>
    </div>
  )
}

/**
 * One brief worked through. Keyed by the brief, so picking another starts from nothing:
 * never a number from the last brief, or the workspace's split, under this one's name.
 */
function WorkedExample({ id, workspace }: { id: string; workspace: ScoreSplit | null }) {
  const picked = useLoad(() => api.get<BriefFull>(`/briefs/${id}`), [id])
  const example = picked.data
  const exampleFailed = !example && !picked.loading && picked.error !== null
  const result = useMemo(() => {
    if (!example?.data) return null
    return score(example.data, blocksFromDoc(example.draft.doc as PMNode), { title: example.draft.seo_title, description: example.draft.description })
  }, [example])
  // Worked out on its own, from the same draft and its last check: neither score touches the other.
  const ai = useMemo(() => {
    if (!example?.data) return null
    const { facts_ticked, facts_missing, ai_check, doc } = example.draft
    return aiScore(aiInputOf(example.data, ai_check ?? null, choicesOf(facts_ticked, facts_missing), example.ai_weights), blocksFromDoc(doc as PMNode))
  }, [example])
  const briefSplit = result ? splitFromWeights(result.weights) : null
  const lines = parts.map((p) => ({ ...p, share: result?.[p.id] ?? 0, of: briefSplit?.[p.id] ?? 0, points: (result?.[p.id] ?? 0) * (result?.weights[p.id] ?? 0) * 100 }))
  return (
    <>
      <p className="mt-2 text-muted-foreground">{exampleFailed ? <>This brief could not be loaded. <button type="button" className="underline underline-offset-2 hover:text-foreground" onClick={() => void picked.reload()}>Try again</button></> : 'As the draft stands now.'}</p>
      {briefSplit && workspace && !sameSplit(briefSplit, workspace) && (
        <p className="mt-1 text-[12px] text-muted-foreground">This brief was built with a split of {shortSplit(briefSplit)}, so its score uses that.</p>
      )}
      <table className="mt-3 w-full tabular-nums">
        <tbody>
          {lines.map((l) => (
            <tr key={l.id} className="h-9">
              <td>{l.name}</td>
              <td className="whitespace-nowrap text-right text-muted-foreground">{result ? `${Number((l.share * 100).toFixed(1))}% of ${l.of}` : '–'}</td>
              <td className="w-16 whitespace-nowrap text-right font-semibold">{result ? l.points.toFixed(1) : '–'}</td>
            </tr>
          ))}
          <tr className="h-12 border-t">
            <td className="font-semibold">Score</td>
            <td className="whitespace-nowrap text-right text-muted-foreground">target {example?.target ?? '–'}</td>
            <td className="whitespace-nowrap text-right text-[22px] font-bold tracking-[-0.03em]">{result ? result.score : '–'}</td>
          </tr>
        </tbody>
      </table>
      <div className="relative mt-2 h-2 rounded-full bg-track">
        <div className="h-full rounded-full bg-foreground transition-[width] duration-200" style={{ width: `${result?.score ?? 0}%` }} />
        <div className="absolute -top-1 h-4 w-[3px] rounded-full bg-(--brand)" style={{ left: `calc(${example?.target ?? 80}% - 1.5px)`, visibility: example ? undefined : 'hidden' }} />
      </div>
      {ai && (
        <table className="mt-5 w-full border-t tabular-nums" aria-label="AI search score">
          <tbody>
            {AI_PARTS.map((p) => (
              <tr key={p.id} className="h-9">
                <td>{p.name}</td>
                <td className="whitespace-nowrap text-right text-muted-foreground">{ai.score === null ? '–' : `${Number(((ai[p.id] ?? 0) * 100).toFixed(1))}% of ${ai.weights[p.id]}`}</td>
                <td className="w-16 whitespace-nowrap text-right font-semibold">{ai.score === null ? '–' : ((ai[p.id] ?? 0) * ai.weights[p.id]).toFixed(1)}</td>
              </tr>
            ))}
            <tr className="h-12 border-t">
              <td className="font-semibold" colSpan={2}>AI search score</td>
              <td className="whitespace-nowrap text-right text-[22px] font-bold tracking-[-0.03em]">{ai.score ?? '–'}</td>
            </tr>
          </tbody>
        </table>
      )}
      <p className="mt-4 text-[12.5px] text-muted-foreground">Shares are rounded here; points use the exact figures. Writers see the same working when they click a score in the editor.</p>
    </>
  )
}
