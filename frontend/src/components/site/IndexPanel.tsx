// One page beside the Indexing list: how it stands with Google, why, and how that changed.
import { useEffect, useRef, type ReactNode } from 'react'
import { ExternalLink, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { shortDate } from '@/lib/format'
import { named, STATUS } from '@/lib/indexing'
import { plural, shortAddress } from '@/lib/sites'
import type { IndexChange, IndexDetail, IndexRow, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'

const FEW = 5
const out = 'inline-flex max-w-full items-center gap-1 hover:underline'

export function IndexPanel({ site, row: listed, over, busy, every, problem, now, onCheck, close }: { site: Site; row: IndexRow; over: boolean; busy: boolean; every: number | null; problem: string; now: ReactNode; onCheck?: () => void; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [listed.id])
  const { data, error, fresh, reload } = useLoad(() => api.get<IndexDetail>(`/sites/${site.id}/google-index/pages/${listed.id}`), [listed.id, listed.checked], every)
  // Its answer can come after this was last loaded, and one Google refused changes nothing in the list.
  const again = useRef(reload)
  again.current = reload
  const polled = useRef(every)
  useEffect(() => {
    if (polled.current !== null && every === null) void again.current()
    polled.current = every
  }, [every])
  // The page's own answer is newer than a list it may have left.
  const row = data?.row.id === listed.id ? data.row : listed
  const address = shortAddress(row.address, site.home)
  const title = row.title || address
  // Asking changes nothing for a page that says no, leads elsewhere or can't be read.
  const askable = row.status === 'not-indexed' && !row.google_address && !row.own_address && !/redirect|removal/i.test(row.reason) && !!data && ['', 'ALLOWED'].includes(data.robots) && ['', 'INDEXING_ALLOWED'].includes(data.indexing) && ['', 'SUCCESSFUL'].includes(data.fetch)
  const short = (a: string) => shortAddress(a, site.home)
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${title}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <div className="min-w-0 flex-1">
            <h2 className="wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{title}</h2>
            <a href={row.address} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex max-w-full items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground"><span className="wrap-anywhere">{address}</span><ExternalLink aria-hidden className="size-3 flex-none" /></a>
          </div>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          <section aria-label="Status">
            <b className="block text-[15px] font-semibold">{!row.checked ? 'Not checked yet' : row.reason || STATUS[row.status]}</b>
            {data?.meaning && <p className="mt-1">{data.meaning}</p>}
            {row.checked && <p className="mt-1 text-[12.5px] text-muted-foreground">Checked {shortDate(row.checked)}</p>}
            <div className="mt-3 flex flex-wrap gap-2">
              {data?.link && askable && <a href={data.link} target="_blank" rel="noreferrer" className={primary}>Ask to index<ExternalLink aria-hidden className="size-3.5" /></a>}
              {data?.link && !askable && <a href={data.link} target="_blank" rel="noreferrer" className="btn max-sm:h-10!">Open in Search Console<ExternalLink aria-hidden className="size-3.5" /></a>}
              {onCheck && <button className="btn max-sm:h-10!" disabled={busy} onClick={onCheck}>Check now</button>}
            </div>
            {data?.link && askable && <p className="mt-2 text-[12.5px] text-muted-foreground">Opens Search Console. Press Request Indexing there, as Google doesn’t let other apps ask.</p>}
            {!onCheck && <p className="mt-2 text-[12.5px] text-muted-foreground">It can’t be checked, as none of the site’s Search Console properties has it.</p>}
            {/* The screen says these too, behind this when it covers the screen. */}
            {over && (problem || now) && <div className="mt-3">{problem ? <Notice tone="over">{problem}</Notice> : now}</div>}
          </section>
          {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
          {!error && !data && <p className="text-muted-foreground">Loading…</p>}
          {data?.error && <Notice tone="over">{data.error}</Notice>}
          {data && row.checked && (
            <div className={`space-y-6 ${fresh ? '' : 'opacity-60'}`}>
              <dl className="grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-2">
                <Fact name="Last crawled">{row.crawled ? <>{shortDate(row.crawled)}{data.crawled_as && <span className="text-muted-foreground"> {named(data.crawled_as).toLowerCase()}</span>}</> : 'Never'}</Fact>
                {data.fetch && <Fact name="Reading the page">{named(data.fetch)}</Fact>}
                {data.robots && <Fact name="Crawling">{named(data.robots)}</Fact>}
                {data.indexing && <Fact name="Indexing">{named(data.indexing)}</Fact>}
                <Fact name="Google’s address">{data.google_canonical ? (row.google_address ? <a href={row.google_address} target="_blank" rel="noreferrer" className={out}><span className="wrap-anywhere">{short(row.google_address)}</span></a> : 'This page') : 'Not given'}</Fact>
                <Fact name="Your address">{data.user_canonical ? (row.own_address ? <a href={row.own_address} target="_blank" rel="noreferrer" className={out}><span className="wrap-anywhere">{short(row.own_address)}</span></a> : 'This page') : row.crawled ? 'No canonical tag' : 'Not known'}</Fact>
              </dl>
              <section>
                <h3 className="mb-1 font-medium">Rich results</h3>
                {data.rich.length === 0 ? <p className="text-muted-foreground">{row.crawled ? 'Google found none.' : 'Not known, as Google hasn’t read the page.'}</p> : (
                  <ul className="divide-y">
                    {data.rich.map((r) => (
                      <li key={r.type} className="py-2">
                        <span className="flex justify-between gap-3"><span>{r.type}</span><span className="tabular-nums text-muted-foreground">{plural(r.items, 'item')}</span></span>
                        {r.issues.map((i) => <span key={i.message} className={`block text-[12.5px] ${i.error ? 'text-over' : 'text-muted-foreground'}`}>{i.error ? 'Error' : 'Warning'}: {i.message}</span>)}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              <section>
                <h3 className="mb-1 font-medium">History</h3>
                <ol className="divide-y">{data.history.map((c, n) => <Changed key={c.seen} now={c} before={data.history[n + 1]} short={short} />)}</ol>
              </section>
              <Addresses title="In sitemaps" none="In no sitemap Google knows of." list={data.sitemaps} short={short} />
              <Addresses title="Linked from" none="Google names no page linking here." list={data.linked_from} short={short} />
            </div>
          )}
        </div>
      </aside>
    </>
  )
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return <><dt className="text-muted-foreground">{name}</dt><dd className="min-w-0">{children}</dd></>
}

/** What was different from the time before. The oldest is how it first stood. */
export function differences(now: IndexChange, before: IndexChange | undefined, short: (address: string) => string): string[] {
  if (!before) return []
  const said: string[] = []
  if (now.google_address !== before.google_address) said.push(now.google_address ? `Google picked ${short(now.google_address)}` : 'Google no longer picks another address')
  if (now.own_address !== before.own_address) said.push(now.own_address ? `Canonical tag names ${short(now.own_address)}` : 'Canonical tag no longer names another address')
  if (now.robots !== before.robots && now.robots) said.push(`Crawling: ${named(now.robots).toLowerCase()}`)
  if (now.indexing !== before.indexing && now.indexing) said.push(`Indexing: ${named(now.indexing).toLowerCase()}`)
  if (now.fetch !== before.fetch && now.fetch) said.push(`Reading the page: ${named(now.fetch).toLowerCase()}`)
  if (now.rich !== before.rich) said.push(`Rich results: ${now.rich ? named(now.rich).toLowerCase() : 'none found'}`)
  return said
}

function Changed({ now, before: earlier, short }: { now: IndexChange; before: IndexChange | undefined; short: (address: string) => string }) {
  // At another address it was another page to Google.
  const before = earlier?.address === now.address ? earlier : undefined
  const turned = before && before.status !== now.status && now.status !== 'unknown'
  return (
    <li className="flex gap-3 py-2">
      <time dateTime={now.seen} className="w-[88px] flex-none tabular-nums text-muted-foreground">{shortDate(now.seen)}</time>
      <span className="min-w-0">
        <span className={turned ? (now.status === 'indexed' ? 'font-medium text-good' : 'font-medium text-over') : 'font-medium'}>{now.reason || STATUS[now.status]}</span>
        {differences(now, before, short).map((d) => <span key={d} className="block wrap-anywhere text-[12.5px] text-muted-foreground">{d}</span>)}
        {!before && <span className="block text-[12.5px] text-muted-foreground">{earlier ? 'First check at this address' : 'First check'}</span>}
        {now.address && <span className="block wrap-anywhere text-[12.5px] text-muted-foreground">As {short(now.address)}</span>}
      </span>
    </li>
  )
}

function Addresses({ title, none, list, short }: { title: string; none: string; list: string[]; short: (address: string) => string }) {
  return (
    <section>
      <h3 className="mb-1 font-medium">{title}</h3>
      {list.length === 0 ? <p className="text-muted-foreground">{none}</p> : (
        <ul className="space-y-1">
          {list.slice(0, FEW).map((a) => <li key={a}><a href={a} target="_blank" rel="noreferrer" className={out}><span className="wrap-anywhere">{short(a)}</span></a></li>)}
          {list.length > FEW && <li className="text-muted-foreground">and {list.length - FEW} more</li>}
        </ul>
      )}
    </section>
  )
}
