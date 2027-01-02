// A page's links inside its site: which pages link to it, what it links to, and the words used.
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { shortAddress } from '@/lib/sites'
import type { PageLinkOut, PageLinks as Found, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

// How many of a long list show before asking for the rest.
const SHOWN = 10

type Row = { key: string; name: string; href: string; said: string; warn?: string }

export function PageLinks({ site, page }: { site: Site; page: string }) {
  const { data, error, fresh, reload } = useLoad(() => api.get<Found>(`/sites/${site.id}/pages/${page}/links`), [site.id, page])
  if (error) return <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>
  if (!data || !fresh) return <p className="text-muted-foreground">Loading links…</p>
  const part = data.read < data.listed
  return (
    <div className="space-y-4">
      <section>
        <h3 className="font-medium">Links to this page <span className="tabular-nums text-muted-foreground">{data.read > 0 ? data.into.length : ''}</span></h3>
        {part && <p className="mt-0.5 text-[12.5px] text-muted-foreground">{data.read === 0 ? 'Read the site’s pages to see links.' : `Links are known for ${data.read} of ${data.listed} pages, so some may be missing.`}</p>}
        {data.into.length > 0 ? (
          <List key={page} rows={data.into.map((r) => ({ key: r.page, name: r.title || shortAddress(r.address, site.home), href: r.address, said: said(r.words, r.in_text) }))} />
        ) : data.read > 0 && <p className="mt-1 text-muted-foreground">{part ? 'None of the pages read links here.' : 'No page links here.'}</p>}
      </section>
      <section>
        <h3 className="font-medium">Links on this page <span className="tabular-nums text-muted-foreground">{data.out?.length ?? ''}</span></h3>
        {data.out === null ? <p className="mt-1 text-muted-foreground">Read this page to see its links.</p>
          : data.out.length === 0 ? <p className="mt-1 text-muted-foreground">It links to no other page of the site.</p>
          : <List key={page} rows={data.out.map((r) => ({ key: r.address, name: r.title || shortAddress(r.address, site.home), href: r.address, said: said(r.words, r.in_text), warn: warning(r, site) }))} />}
      </section>
    </div>
  )
}

const said = (words: string[], inText: boolean): string => `${words.length ? words.map((w) => `“${w}”`).join(', ') : 'No anchor text'}${inText ? '' : ' · Menu or footer'}`

function warning(r: PageLinkOut, site: Site): string | undefined {
  if (r.broken) return `Broken: returns ${r.status}`
  if (r.redirected) return r.final ? `Redirects to ${shortAddress(r.final, site.home)}` : 'Redirects'
  return undefined
}

function List({ rows }: { rows: Row[] }) {
  return (
    <div className="mt-1">
      <Rows rows={rows.slice(0, SHOWN)} />
      {rows.length > SHOWN && (
        <details>
          <summary className="cursor-pointer py-1 text-[12.5px] font-medium underline underline-offset-2">Show {rows.length - SHOWN} more</summary>
          <Rows rows={rows.slice(SHOWN)} />
        </details>
      )}
    </div>
  )
}

function Rows({ rows }: { rows: Row[] }) {
  return (
    <ul>
      {rows.map((r) => (
        <li key={r.key} className="border-t py-1.5 first:border-t-0">
          <a href={r.href} target="_blank" rel="noreferrer" className="wrap-anywhere font-medium hover:underline">{r.name}</a>
          <p className="wrap-anywhere text-[12.5px] text-muted-foreground">{r.said}</p>
          {r.warn && <p className="wrap-anywhere text-[12.5px] font-medium text-over">{r.warn}</p>}
        </li>
      ))}
    </ul>
  )
}
