// Everything Google's Natural Language service recognized on the ranking pages, in the terms or not.
import { useMemo } from 'react'
import type { Brief } from '@openoptimize/scorer'
import { outReason, pagesWith, unlistedOf, saliencePct, typeName, type Entity } from '@/lib/entities'
import { Explained, GoogleNlp, NlpBadge, RankingPages } from './Evidence'

export type Sort = 'pages' | 'salience' | 'name'

/** Every entity in a table that sorts. A row opens the term it became, or says why it is not one. */
export function EntityList({ brief, entities, open, sort, setSort }: { brief: Brief; entities: Entity[]; open: (entity: Entity) => void; sort: Sort; setSort: (sort: Sort) => void }) {
  const read = brief.competitors.filter((c) => !c.excluded).length
  const unlisted = unlistedOf(brief)
  const rows = useMemo(() => {
    const by: Record<Sort, (a: Entity, b: Entity) => number> = {
      pages: (a, b) => pagesWith(b) - pagesWith(a) || b.average - a.average,
      salience: (a, b) => b.average - a.average,
      name: (a, b) => a.name.localeCompare(b.name, 'en'),
    }
    return entities.map((e, index) => ({ e, index })).sort((a, b) => by[sort](a.e, b.e) || a.index - b.index)
  }, [entities, sort])
  const head = (key: Sort, label: string, numeric = false) => (
    <th scope="col" className={numeric ? 'n' : undefined} aria-sort={sort === key ? (key === 'name' ? 'ascending' : 'descending') : undefined}>
      <button type="button" aria-pressed={sort === key} onClick={() => setSort(key)}>{label}</button>
    </th>
  )
  return (
    <div className="ev">
      <h2 className="ev-title">
        <Explained label={`${entities.length} ${entities.length === 1 ? 'entity' : 'entities'}`}>Words Google's Natural Language API recognized on 2 or more of the {read} ranking pages, and any of your terms it recognized on one.</Explained>
      </h2>
      <table className="ev-table mt-3!">
        <thead>
          <tr>{head('name', 'Entity')}<th scope="col">Type</th>{head('pages', 'Pages', true)}{head('salience', 'Salience', true)}<th scope="col" className="n">In terms</th></tr>
        </thead>
        <tbody>
          {rows.map(({ e, index }) => (
            <tr key={index} data-zero={!e.term}>
              <td>
                <button type="button" data-opens={`entity:${e.id}`} className="text-left font-medium text-foreground underline-offset-2 [overflow-wrap:anywhere] hover:underline" onClick={() => open(e)}>{e.name}</button>
                {!e.term && <span className="block text-[12px]">{outReason(e.out)[0]}</span>}
              </td>
              <td className="pl-2!">{typeName(e.type)}</td>
              <td className="n">{pagesWith(e)}</td>
              <td className="n">{saliencePct(e.average)}</td>
              <td className="n">{e.term ? 'Yes' : 'No'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {unlisted > 0 && <p className="mt-3 text-[12.5px] text-muted-foreground">{unlisted.toLocaleString('en-AU')} more {unlisted === 1 ? 'word was' : 'words were'} on one page only and {unlisted === 1 ? 'is' : 'are'} not listed.</p>}
    </div>
  )
}

/** A word Google recognized that is not a term: why, what Google says about it, and a way to add it. */
export function EntityEvidence({ brief, entity, add, busy, failed }: { brief: Brief; entity: Entity; add?: () => void; busy: boolean; failed: string }) {
  const [label, about] = outReason(entity.out)
  const domains = brief.competitors.filter((c) => !c.excluded).map((c) => c.domain)
  return (
    <div className="ev">
      <div className="flex flex-wrap items-center gap-2"><h2 className="ev-title min-w-0 [overflow-wrap:anywhere]">{entity.name}</h2><NlpBadge /><span className="badge" data-quiet>Not in terms</span></div>
      <div className="ev-sub"><Explained label={label}>{about}{add && entity.out !== 'off' ? ' You can still add it.' : ''}</Explained></div>
      <GoogleNlp entity={entity} domains={domains} pages />
      <RankingPages brief={brief} entity={entity} />
      {add && entity.out !== 'off' && (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button className="btn" disabled={busy} title="Rebuilds the brief from the same pages. No new search." onClick={add}>Add term</button>
          {failed && <span className="text-[12.5px] text-over" role="alert">{failed}</span>}
        </div>
      )}
    </div>
  )
}
