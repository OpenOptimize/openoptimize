import { useState } from 'react'
import { Link } from 'react-router'
import { Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Blank, Foot, primary, SiteHead } from '@/components/site/bits'
import { PageLink, pageName, Shape } from '@/components/site/Marks'
import { MovedPages } from '@/components/site/MovedPages'
import { NoteDialog } from '@/components/site/NoteDialog'
import { PageChanges } from '@/components/site/PageChanges'
import { SeoTests } from '@/components/site/SeoTests'
import { Updates } from '@/components/site/Updates'
import { WithSite } from '@/components/site/WithSite'
import { api } from '@/lib/api'
import { googleToday, MARK_KINDS } from '@/lib/marks'
import { useAddress } from '@/lib/page'
import { useCan } from '@/lib/session'
import { count, daysName } from '@/lib/sites'
import type { ChangeList, DayRange, Mark, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const NAMED = 3
/** The chosen kind can be off the edge of a narrow window. */
const inSight = (button: HTMLButtonElement | null) => button?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })

/** What changed on a site and when, the newest first (decision 0170). */
export function Changes() {
  return <WithSite>{(site) => <List key={site.id} site={site} />}</WithSite>
}

function List({ site }: { site: Site }) {
  const can = useCan()
  const [params, change] = useAddress()
  const [writing, setWriting] = useState<{ note?: Mark; days: DayRange } | null>(null)
  const kind = MARK_KINDS.find((k) => k.kind === params.get('kind'))?.kind ?? ''
  const page = Number(params.get('page')) || 1
  const { data, error, fresh, reload } = useLoad(() => api.get<ChangeList>(`/sites/${site.id}/changes?${new URLSearchParams({ kind, page: String(page) })}`), [site.id, kind, page])
  const today = googleToday()
  const add = can('change') && <button className={primary} onClick={() => setWriting({ days: { start: today, end: today } })}><Plus aria-hidden className="size-4" />Add note</button>
  const all = data ? Object.values(data.kinds).reduce((a, b) => a + b, 0) : 0
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <SiteHead site={site} title="Changes" count={data && kind !== 'page' && kind !== 'update' && kind !== 'test' && kind !== 'move' ? count(data.total) : undefined}>{all > 0 && kind !== 'test' && kind !== 'move' && add}</SiteHead>
      {!data ? (
        error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
          : <p className="px-6 text-muted-foreground max-sm:px-4">Loading…</p>
      ) : (
        <>
          <div className="flex-none px-6 pb-2 max-sm:px-4">
            {error && <div className="mb-4"><Notice tone="over">{error.message}</Notice></div>}
            <div className="mb-2 max-w-full overflow-x-auto">
              <span role="group" aria-label="Show" className="seg max-sm:flex-wrap">
                {([['', 'All'], ...MARK_KINDS.map((k) => [k.kind, k.label])] as [string, string][]).map(([value, label]) => <button key={value} aria-pressed={kind === value} ref={kind === value ? inSight : undefined} className="max-sm:h-9!" onClick={() => change({ kind: value, open: '', what: '', of: '', to: '', page: '' })}>{label}</button>)}
              </span>
            </div>
          </div>
          {kind === 'move' ? <MovedPages site={site} to={params.get('to')} page={page} change={change} reload={() => void reload()} />
            : kind === 'test' ? <SeoTests site={site} open={params.get('open') ?? ''} page={page} change={change} reload={() => void reload()} />
            : kind === 'page' ? <PageChanges site={site} params={params} change={change} />
            : kind === 'update' && can('manage') ? <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4"><Updates site={site} open={params.get('open') ?? ''} set={(open) => change({ open })} /></div>
              : all === 0 && !kind ? <Blank title="Nothing has changed yet"><p className="max-w-[44ch] text-muted-foreground">Notes, pages sent to WordPress from here, Google’s search updates and changes to your pages are listed here.</p>{add}</Blank>
                : (
                  <>
                    <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4">
                      <ul className={`divide-y ${fresh ? '' : 'opacity-60'}`} aria-busy={!fresh}>
                        {data.rows.map((mark) => <Row key={`${mark.kind}${mark.id}`} site={site} mark={mark} edit={mark.kind === 'note' && can('change') ? () => setWriting({ note: mark, days: { start: mark.start, end: mark.end ?? mark.start } }) : undefined} />)}
                      </ul>
                      {data.rows.length === 0 && <Blank title="None of these yet" />}
                    </div>
                    <Foot total={data.total} page={data.page} size={data.page_size} set={(n) => change({ page: n > 1 ? String(n) : '' })} />
                  </>
                )}
        </>
      )}
      {writing && <NoteDialog site={site} note={writing.note} days={writing.days} saved={() => void reload()} close={() => setWriting(null)} />}
    </div>
  )
}

function Row({ site, mark, edit }: { site: Site; mark: Mark; edit?: () => void }) {
  const can = useCan()
  const about = mark.pages.slice(0, NAMED)
  const facts = [mark.kind === 'test' && 'SEO test', mark.kind === 'send' && mark.score !== null && `Content score ${Math.round(mark.score)}`, mark.by].filter(Boolean).join(' · ')
  return (
    <li className="flex gap-4 py-3 max-sm:flex-wrap max-sm:gap-x-2 max-sm:gap-y-1">
      <span className="w-40 flex-none tabular-nums text-muted-foreground max-sm:order-1 max-sm:w-auto">{mark.end ? daysName(mark.start, mark.end) : `Since ${daysName(mark.start, mark.start)}`}</span>
      <span className="flex h-[1.5em] flex-none items-center max-sm:order-0"><svg aria-hidden width="10" height="10" className="overflow-visible"><Shape kind={mark.kind} /></svg></span>
      <div className="min-w-0 flex-1 max-sm:order-2 max-sm:basis-full">
        {edit ? <button className="block max-w-full text-left font-medium wrap-anywhere hover:underline" aria-label={`Edit note: ${mark.title}`} onClick={edit}>{mark.title}</button>
          : mark.brief ? <Link to={`/briefs/${mark.brief}`} title="Open the brief" className="block font-medium hover:underline">{mark.title}</Link>
            : mark.kind === 'update' && can('manage') ? <Link to={`/sites/${site.id}/changes?${new URLSearchParams({ kind: 'update', open: mark.id })}`} title="See what it did" className="block font-medium hover:underline">{mark.title}</Link>
              : mark.kind === 'test' ? <Link to={`/sites/${site.id}/changes?${new URLSearchParams({ kind: 'test', open: mark.id })}`} title="See the test" className="block font-medium hover:underline">{mark.title}</Link>
              : mark.kind === 'move' ? <Link to={`/sites/${site.id}/changes?kind=move`} title="See which pages moved" className="block font-medium hover:underline">{mark.title}</Link>
              : mark.kind === 'page' ? <Link to={`/sites/${site.id}/changes?kind=page`} title="See what changed" className="block font-medium hover:underline">{mark.title}</Link>
                : <span className="block font-medium wrap-anywhere">{mark.title}</span>}
        <span className="mt-0.5 flex flex-wrap gap-x-3 text-muted-foreground">
          {mark.kind === 'update' ? <span>Google update</span> : mark.kind === 'page' && !about.length ? <span>Found when the pages were read</span> : mark.kind === 'move' && !about.length ? <span>Now at new addresses</span> : mark.whole_site ? <span>Whole site</span> : about.map((page) => <PageLink key={page.address} site={site} page={page} />)}
          {mark.pages.length > NAMED && <span title={mark.pages.slice(NAMED).map((p) => pageName(p, site)).join('\n')}>and {count(mark.pages.length - NAMED)} more</span>}
        </span>
      </div>
      {facts && <span className="flex-none text-right text-muted-foreground max-sm:order-3 max-sm:basis-full max-sm:text-left">{facts}</span>}
    </li>
  )
}
