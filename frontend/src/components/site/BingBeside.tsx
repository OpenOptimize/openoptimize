// Queries one search engine ranks the site well for and the other doesn't (decision 0183).
import { api } from '@/lib/api'
import { count, daysName, plural, shown } from '@/lib/sites'
import type { BingBeside, BingBesideRow, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Blank } from './bits'

export function BingBesideView({ site, asked, open }: { site: Site; asked: string; open: (query: string) => void }) {
  const { data, error, reload } = useLoad(() => api.get<BingBeside>(`/sites/${site.id}/bing/beside?${asked}`), [asked])
  if (!data) {
    return error ? <Blank title="This didn’t load"><p className="text-muted-foreground">{error.message}</p><button className="btn" onClick={() => void reload()}>Try again</button></Blank>
      : <p className="px-6 pb-6 text-muted-foreground max-sm:px-4">Loading…</p>
  }
  if (!data.google) return <Blank title={data.note || 'Google has no queries for these dates'} />
  return (
    <div className="space-y-6">
      <p className="text-muted-foreground" title="A query counts when both list it with a position. Page one is position 10 or better. A query either leaves out could be anywhere, so it isn’t counted.">
        {daysName(data.start, data.end)}. {plural(data.compared, 'query', 'queries')} in both{data.bing_only > 0 && `, ${count(data.bing_only)} only Bing lists`}.
      </p>
      {data.notes.map((note) => <p key={note} className="text-[12.5px] text-muted-foreground">{note}</p>)}
      <List title="Page one on Bing, not on Google" rows={data.bing} total={data.bing_total} open={open} />
      <List title="Page one on Google, not on Bing" rows={data.other} total={data.other_total} open={open} />
    </div>
  )
}

function List({ title, rows, total, open }: { title: string; rows: BingBesideRow[]; total: number; open: (query: string) => void }) {
  return (
    <section aria-label={title}>
      <h2 className="font-semibold">{title}{total > 0 && ` (${count(total)})`}</h2>
      {rows.length === 0 ? <p className="text-muted-foreground">No queries.</p> : (
        <table className="ev-table">
          <thead><tr><th scope="col">Query</th><th scope="col" className="n">Bing position</th><th scope="col" className="n">Google position</th><th scope="col" className="n max-sm:hidden">Bing impressions</th><th scope="col" className="n max-sm:hidden">Google impressions</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.query}>
                <td className="wrap-anywhere"><button className="text-left font-medium hover:underline" onClick={() => open(r.query)}>{r.query}</button></td>
                <td className="n">{shown(r.bing.position, 'position')}</td>
                <td className="n">{shown(r.google.position, 'position')}</td>
                <td className="n max-sm:hidden">{count(r.bing.impressions)}</td>
                <td className="n max-sm:hidden">{count(r.google.impressions)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {total > rows.length && <p className="text-[12.5px] text-muted-foreground">The {count(rows.length)} shown most.</p>}
    </section>
  )
}
