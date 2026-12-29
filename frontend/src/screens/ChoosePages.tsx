import { useState } from 'react'
import { Link } from 'react-router'
import { ArrowLeft } from 'lucide-react'
import { AddPages, domainOf } from '@/components/AddPages'
import { Notice } from '@/components/Head'
import { SiteIcon } from '@/components/SiteIcon'
import { RelatedSearches } from '@/components/RelatedSearches'
import { api, ApiError } from '@/lib/api'
import type { BriefFull } from '@/lib/types'
import { useTitle } from '@/lib/page'

const MIN = 3

/** Between the search and the build: tick which results the brief reads. */
export function ChoosePages({ brief, onChosen, onDelete }: { brief: BriefFull; onChosen: (brief: BriefFull) => void; onDelete: () => void }) {
  const [picked, setPicked] = useState(() => new Set(brief.found.filter((f) => f.ticked ?? f.suggested).map((f) => f.url)))
  // Related searches picked to also cover, not searched yet.
  const [more, setMore] = useState<string[]>([])
  // Addresses added here and not sent yet. Those sent with an extra search come back in `found`.
  const [added, setAdded] = useState<string[]>([])
  const [typing, setTyping] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const ready = picked.size >= MIN && !more.length && !typing
  const readable = brief.found.filter((f) => f.choosable).length
  const keywords = [...new Set(brief.found.filter((f) => !f.added).map((f) => f.keyword))]

  const flip = (url: string) => setPicked((old) => {
    const next = new Set(old)
    if (!next.delete(url)) next.add(url)
    return next
  })

  useTitle(brief.keyword)

  const send = async (path: 'pages' | 'also', extra = {}) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const urls = [...new Set(brief.found.filter((f) => f.choosable && picked.has(f.url)).map((f) => f.url))]
      onChosen(await api.post<BriefFull>(`/briefs/${brief.id}/${path}`, { urls, added: added.filter((url) => picked.has(url)), unticked: added.filter((url) => !picked.has(url)), ...extra }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }

  return (
    <div className="card h-full overflow-y-auto">
      <div className="mx-auto max-w-[780px] px-8 pb-16 pt-10 max-sm:px-4 max-sm:pb-10 max-sm:pt-5">
        <Link to="/briefs" className="-ml-2 inline-flex h-7 items-center gap-1.5 rounded-lg px-2 text-muted-foreground hover:bg-accent hover:text-foreground"><ArrowLeft className="size-4" />Briefs</Link>
        <h1 className="mt-4 text-[20px] font-bold tracking-[-0.02em]">{brief.keyword}</h1>
        <p className="mt-1 text-muted-foreground">Tick the pages this brief should read. The ones already ticked are what a build reads by default.</p>

        {brief.error && !error && <div className="mt-4"><Notice tone="over">{brief.error}</Notice></div>}
        <RelatedSearches related={brief.related ?? []} picked={more} onPick={setMore} busy={busy} typing={typing} onSearch={() => void send('also', { also: more })} />
        {readable + added.length < MIN && <div className="mt-4"><Notice>The search found {readable ? `only ${readable} page${readable === 1 ? '' : 's'}` : 'no pages'} to read. A brief needs at least {MIN}, so add pages of your own below.</Notice></div>}

        {keywords.map((keyword) => (
          <section key={keyword} className="mt-6">
            {keywords.length > 1 && <h2 className="mb-2.5 font-semibold">{keyword}</h2>}
            <ol className="box divide-y">
              {brief.found.filter((f) => f.keyword === keyword && !f.added).map((f) => (
                <li key={f.url}>
                  <label className={`flex items-center gap-4 px-4 py-2.5 max-sm:gap-2.5 max-sm:px-3 ${f.choosable ? 'cursor-pointer hover:bg-accent' : 'opacity-50'}`}>
                    <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={picked.has(f.url)} disabled={!f.choosable || busy} onChange={() => flip(f.url)} />
                    <span className="w-5 flex-none text-right text-[12px] tabular-nums text-muted-foreground">{f.rank}</span>
                    <SiteIcon site={f.url} />
                    <span className="min-w-0 flex-1">
                      {/* On a phone a title gets up to three lines, so pages can be told apart. A note too long to sit
                          beside the domain wraps onto a line of its own, rather than being cut off or cutting off the domain. */}
                      <span className="block truncate font-medium max-sm:line-clamp-3 max-sm:whitespace-normal max-sm:break-words">{f.title || f.domain}</span>
                      <span className="flex flex-wrap gap-x-1 text-[12.5px] text-muted-foreground">
                        <span className="min-w-0 max-w-full truncate">{f.domain}</span>
                        {f.note && <span className="min-w-0 break-words">· {f.note}</span>}
                      </span>
                    </span>
                    {f.choosable && <a href={f.url} target="_blank" rel="noreferrer noopener" className="-mr-2 flex-none rounded-md px-2 py-1.5 text-[12.5px] text-muted-foreground hover:text-foreground hover:underline" onClick={(e) => e.stopPropagation()}>Open</a>}
                  </label>
                </li>
              ))}
            </ol>
          </section>
        ))}

        <AddPages
          pages={[...brief.found.filter((f) => f.added), ...added.map((url) => ({ url, domain: domainOf(url) }))]}
          onTyping={setTyping}
          listed={[...brief.found.filter((f) => f.choosable).map((f) => f.url), ...added]}
          picked={picked} onFlip={flip} busy={busy}
          onAdd={(urls, tick) => { setAdded((old) => [...old, ...urls]); setPicked((old) => new Set([...old, ...tick])) }}
        />

        {error && <div className="mt-4"><Notice tone="over">{error}</Notice></div>}
        <div className="mt-5 flex flex-wrap items-center gap-2">
          <button className="flex h-9 flex-none items-center whitespace-nowrap rounded-[10px] bg-primary px-4 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40" disabled={!ready || busy} onClick={() => void send('pages')}>{busy ? 'Starting…' : 'Build brief'}</button>
          <button className="btn" onClick={onDelete}>Delete</button>
          <span className="ml-auto text-[12.5px] text-muted-foreground max-sm:ml-0 max-sm:basis-full" role="status">{typing ? 'Add the address you typed first, or clear it.' : more.length ? 'Search for the related searches you picked first, or unpick them.' : `${picked.size} chosen. Pick at least ${MIN}.`}</span>
        </div>
      </div>
    </div>
  )
}
