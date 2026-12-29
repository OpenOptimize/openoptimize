import { useState } from 'react'
import type { Brief } from '@openoptimize/scorer'
import { ApiError } from '@/lib/api'
import { useGoogleNote } from '@/lib/google'
import { outdated } from '@/lib/keywords'
import { useSignedIn } from '@/lib/session'
import { CitedBy } from './FactSources'
import { Notice } from './Head'
import { SiteIcon } from './SiteIcon'

const MIN = 3
// A result whose address the search could not give cannot be read at all.
const UNRESOLVED = 'Address could not be worked out'
const presets = [['Top 10', 10], ['Top 20', 20], ['All', Infinity]] as const

/** The pages the brief reads now, to rebuild it from the same ones. */
export const pagesRead = (brief: Brief) => brief.competitors.filter((c) => !c.excluded).map((c) => c.url)

/** Every result the brief lists, with a tick for the ones it reads. A rebuild reads the ticked ones. */
export function PagesPanel({ brief, error, rebuild }: { brief: Brief; error: string; rebuild: (urls: string[]) => Promise<void> }) {
  const all = brief.competitors
  const keywordOf = (c: Brief['competitors'][number]) => c.keyword ?? brief.keyword
  const keywords = [...new Set(all.map(keywordOf))]
  const choosable = all.filter((c) => c.excluded !== UNRESOLVED)
  const [picked, setPicked] = useState(() => new Set(pagesRead(brief)))
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const changed = all.some((c) => picked.has(c.url) !== !c.excluded)
  const google = useGoogleNote(brief)
  const old = outdated(brief.builder, useSignedIn()?.meta?.builder)

  const flip = (url: string) => setPicked((old) => {
    const next = new Set(old)
    if (!next.delete(url)) next.add(url)
    return next
  })
  const top = (n: number) => setPicked(new Set(keywords.flatMap((k) => choosable.filter((c) => keywordOf(c) === k).slice(0, n).map((c) => c.url))))

  const go = async () => {
    if (busy || picked.size < MIN) return
    setBusy(true)
    setFailed('')
    try {
      await rebuild(all.filter((c) => picked.has(c.url)).map((c) => c.url))
    } catch (err) {
      setFailed(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }

  return (
    <div className="ev">
      <div className="ev-title">Pages this brief reads</div>
      <div className="ev-sub">Tick or untick pages, or keep the same ones, then rebuild. Terms, ranges and targets are worked out again from the ticked pages. Your draft is kept.</div>
      {(failed || error) && <div className="mt-3"><Notice tone="over">{failed || `The last rebuild did not work, so the brief is unchanged. ${error}`}</Notice></div>}
      {google && <div className="mt-3"><Notice>{google.text}</Notice></div>}
      {old && <div className="mt-3"><Notice>An older version of OpenOptimize built this brief. Rebuild it to get the current terms and AI facts. Your draft's scores can change.</Notice></div>}
      <div className="mt-4 flex items-center gap-1.5">
        {presets.map(([label, n]) => <button key={label} className="btn h-7! px-2.5! text-[12.5px]" onClick={() => top(n)}>{label}</button>)}
        <span className="ml-auto text-[12.5px] tabular-nums text-muted-foreground" role="status">{picked.size} of {choosable.length} ticked</span>
      </div>
      {keywords.map((keyword) => (
        <section key={keyword} className="mt-4">
          {keywords.length > 1 && <h3 className="mb-1.5 text-[12.5px] font-medium">{keyword}</h3>}
          <ol className="box divide-y">
            {all.filter((c) => keywordOf(c) === keyword).map((c) => {
              const can = c.excluded !== UNRESOLVED
              return (
                <li key={c.url}>
                  <label className={`flex items-center gap-3 px-3 py-2 ${can ? 'cursor-pointer hover:bg-accent' : 'opacity-50'}`}>
                    <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={picked.has(c.url)} disabled={!can} onChange={() => flip(c.url)} />
                    <span className="w-4 flex-none text-right text-[12px] tabular-nums text-muted-foreground">{c.rank}</span>
                    <SiteIcon site={c.url} />
                    <span className="min-w-0 flex-1">
                      <a className="block truncate font-medium hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title} onClick={(e) => e.stopPropagation()}>{c.domain}</a>
                      <span className="block truncate text-[12.5px] text-muted-foreground">
                        {c.excluded ?? `${c.words.toLocaleString('en-AU')} words · scores ${c.score ?? 0}`}
                      </span>
                      <CitedBy brief={brief} url={c.url} />
                      {!c.excluded && c.thin && <span className="block text-[12.5px] text-muted-foreground">Most of the page could not be read</span>}
                    </span>
                  </label>
                </li>
              )
            })}
          </ol>
        </section>
      ))}
      <div className="sticky -bottom-5 -mx-5 -mb-5 mt-4 flex items-center gap-3 border-t bg-(--panel) px-5 py-3 max-sm:flex-wrap max-sm:gap-y-2">
        <button className="flex h-8 flex-none items-center whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40" disabled={busy || picked.size < MIN} onClick={() => void go()}>{busy ? 'Starting…' : 'Rebuild brief'}</button>
        <span className="text-[12.5px] text-muted-foreground">{picked.size < MIN ? `Tick at least ${MIN}.` : `${changed ? '' : 'Same pages. '}No new search. Takes a minute or two.`}</span>
      </div>
    </div>
  )
}
