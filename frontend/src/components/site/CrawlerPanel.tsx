// One address beside the list: the page's own panel when it is one of the site's pages, or its crawlers alone.
import { useEffect, useRef, useState } from 'react'
import { ExternalLink, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { shortAddress } from '@/lib/sites'
import type { OneCrawled, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { History } from './CrawlerHistory'
import { KeywordDialog } from './Keyword'
import { OptimizeDialog, titleOf } from './Optimize'
import { PagePanel } from './PagePanel'

export function CrawlerPanel({ site, open, title, asked, over, close }: { site: Site; open: { page: string } | { at: string }; title: string; asked: string; over: boolean; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  const [doing, setDoing] = useState<'optimize' | 'keyword' | ''>('')
  const wanted = `${new URLSearchParams(open)}&${asked}`
  const { data, error, fresh, reload } = useLoad(() => api.get<OneCrawled>(`/sites/${site.id}/crawlers/address?${wanted}`), [wanted])
  const own = fresh && !!data?.row
  useEffect(() => {
    if (!own) closer.current?.focus({ preventScroll: true })
  }, [own, wanted])
  if (own && data?.row) {
    const row = data.row
    const name = titleOf(row, shortAddress(row.address, site.home))
    return (
      <>
        <PagePanel site={site} row={row} search={data.search} over={over} close={close} crawled={data.history} onOptimize={() => setDoing('optimize')} onKeyword={() => setDoing('keyword')} />
        {doing === 'keyword' && <KeywordDialog site={site} row={row} title={name} search={data.search} close={() => setDoing('')} saved={() => void reload()} />}
        {doing === 'optimize' && <OptimizeDialog site={site} row={row} title={name} cost={data.cost} paid={data.cost_paid} close={() => setDoing('')} />}
      </>
    )
  }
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
            {data && fresh && <a href={data.address} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground">Open<ExternalLink aria-hidden className="size-3 flex-none" /></a>}
          </div>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          {error ? <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>
            : !data || !fresh ? <p className="text-muted-foreground">Loading…</p>
              : <><p className="text-muted-foreground">This isn’t one of the site’s pages.</p>{data.history && <History history={data.history} />}</>}
        </div>
      </aside>
    </>
  )
}
