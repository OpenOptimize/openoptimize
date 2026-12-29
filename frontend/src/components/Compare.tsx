// The Compare view: the draft's figures beside the ranking pages'. Someone who can change the brief can set
// their own targets here (decision 0097); on a share link and for a viewer it is for reading only.
import { SiteIcon } from './SiteIcon'
import { useState } from 'react'
import type { Brief, Result } from '@openoptimize/scorer'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { TargetEdit } from './Targets'
import { originalText, rangesSet, setBy, type TargetChange } from '@/lib/targets'
import { measuresOf, pageFigure, pagesOf, sitsText, sortPages, usualText, type Measure, type PageSort } from '@/lib/compare'

const figure = (n: number) => n.toLocaleString('en-AU')
const SHORT = { words: 'Words', headings: 'Heads', paragraphs: 'Paras', images: 'Images', grade: 'Grade' } as const

/** The usual range as a band, with the draft's figure marked on the same scale. */
function RangeBar({ measure: { yours, range, sits, id } }: { measure: Measure }) {
  if (!range || yours === null) return null
  // Room past whichever is higher, so neither the band nor the mark sits on the edge.
  const top = Math.max(range.max ?? range.min * 2, yours, 1) * 1.15
  const at = (n: number) => `${(100 * n) / top}%`
  const status = sits === 'in' || (id === 'grade' && sits === 'below') ? 'ok' : sits === 'below' ? 'low' : 'over'
  return (
    <span className="range mt-2 mb-1" data-status={status} aria-hidden>
      {/* A range of one number still needs a band to see. */}
      <span className="range-band" style={{ minWidth: 4, left: at(range.min), right: range.max === undefined ? 0 : `calc(100% - ${at(range.max)})` }} />
      <span className="range-mark" style={{ left: at(yours) }} />
    </span>
  )
}

export function CompareView({ brief, result, setTargets }: { brief: Brief; result: Result; setTargets?: (change: TargetChange) => Promise<void> }) {
  const [sort, setSort] = useState<PageSort>({ by: 'rank', down: false })
  const measures = measuresOf(brief, result, { settable: Boolean(setTargets) })
  const changed = measures.some((m) => m.original !== undefined)
  const read = pagesOf(brief)
  const columns = measures.filter((m) => read.some((c) => pageFigure(c, m.id) !== undefined))
  // With pages of both kinds, the main keyword's set the ranges. With none of its own, the rest do.
  const isOther = (c: (typeof read)[number]) => Boolean(c.keyword) && c.keyword !== brief.keyword
  const mainSets = read.some(isOther) && !read.every(isOther)
  // With one or two pages to go by, the builder's range runs to the highest of them.
  const few = (mainSets ? read.filter((c) => !isOther(c)) : read).length < 3
  // The note is about the ranking pages' own ranges, so a changed target counts as what it replaced.
  const usual = measures.map((m) => ({ scored: m.scored, range: m.original === undefined ? m.range : m.original }))
  const ranged = usual.some((m) => m.scored && m.range?.max !== undefined)
  const least = usual.some((m) => m.range && m.range.max === undefined)
  const wide = columns.length + 1
  // The highest first, which is what someone comparing looks for; the results' own order starts from the top.
  const press = (by: PageSort['by']) => setSort((old) => (old.by === by ? { by, down: !old.down } : { by, down: by !== 'rank' }))
  // The name holds the word on the button as well as the full one, so it answers to both by voice.
  const button = (by: PageSort['by'], label: string, full = label) => (
    <button type="button" aria-label={`Sort by ${full.toLowerCase()}${full.toLowerCase().includes(label.toLowerCase()) ? '' : ` (${label})`}${by === 'rank' && sort.by === by ? (sort.down ? ', last first' : ', first to last') : ''}`} className="underline underline-offset-2 aria-pressed:font-medium aria-pressed:text-foreground" aria-pressed={sort.by === by} title={full} onClick={() => press(by)}>
      {label}{sort.by === by && (sort.down ? <ArrowDown className="ml-px inline size-2.5 align-[-1px]" aria-hidden /> : <ArrowUp className="ml-px inline size-2.5 align-[-1px]" aria-hidden />)}
    </button>
  )
  const sorted = (by: PageSort['by']) => (sort.by === by ? (sort.down ? 'descending' : 'ascending') : undefined)

  return (
    <div className="ev">
      <h2 className="ev-title">Your draft and the ranking pages</h2>
      <p className="ev-sub">Figures marked Scored are checks in the content score. The rest are a guide and never change it.</p>
      <table className="ev-table mt-3!">
        <thead>
          <tr><th scope="col">Figure</th><th scope="col" className="n">Yours</th><th scope="col" className="pl-4!">{changed ? 'Range' : 'Usual range'}</th></tr>
        </thead>
        <tbody>
          {measures.map((m) => (
            <tr key={m.id} data-measure={m.id}>
              <th scope="row" className="border-t py-2! align-top text-[13px]! font-medium! text-foreground!">
                {m.name}
                <span className="block text-[12px] font-normal text-muted-foreground">{m.scored ? 'Scored' : 'Guide'}</span>
              </th>
              <td className="n py-2! text-[15px] font-medium">{m.yours === null ? '–' : figure(m.yours)}</td>
              <td className="w-[55%] py-2! pl-4!">
                <span className="flex flex-wrap justify-between gap-x-2">
                  {m.range && <span className="tabular-nums">{usualText(m.range)}</span>}
                  <span className={m.range ? 'font-medium' : 'text-muted-foreground'}>{sitsText(m)}</span>
                </span>
                <RangeBar measure={m} />
                {m.original !== undefined && <span className="block text-[12.5px] text-muted-foreground"><span className="font-medium text-foreground">{setBy(Boolean(setTargets))}.</span> {originalText(m.original)}</span>}
                {setTargets && m.target && <TargetEdit id={m.target} now={m.range ?? {}} isSet={m.original !== undefined} save={setTargets} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {rangesSet(brief) && <p className="ev-note">A score against a range set for this brief does not compare with the ranking pages’ scores, which are against their own.</p>}

      <h3 className="ev-h">Ranking pages</h3>
      {/* Outside the table: the position is in each page's own heading, so no column is headed by it. */}
      <p className="mt-2 text-[11.5px] text-muted-foreground">{button('rank', 'Search position')}</p>
      <table className="ev-table compare-pages">
        <thead>
          <tr>
            {columns.map((m) => <th key={m.id} scope="col" className="n" aria-sort={sorted(m.id)}>{button(m.id, SHORT[m.id], m.name)}</th>)}
            <th scope="col" className="n" aria-sort={sorted('score')}>{button('score', 'Score')}</th>
          </tr>
        </thead>
        {/* Each page is two lines, its name over its figures: six columns and a name do not fit a phone side by side. */}
        {sortPages(read, sort).map((c) => (
          <tbody key={c.url}>
            <tr>
              <th scope="rowgroup" colSpan={wide}>
                <span className="flex items-center gap-2">
                  <span className="ev-rank">{c.rank || '+'}</span>
                  <SiteIcon site={c.url} />
                  <a className="ev-name min-w-0 hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}>{c.domain}</a>
                </span>
                {c.keyword && c.keyword !== brief.keyword && <span className="block text-[12px] font-normal text-muted-foreground">Found for “{c.keyword}”</span>}
                {c.thin && <span className="block text-[12px] font-normal text-muted-foreground">Most of the page could not be read</span>}
              </th>
            </tr>
            <tr>
              {columns.map((m) => { const n = pageFigure(c, m.id); return <td key={m.id} className="n">{n === undefined ? '–' : figure(n)}</td> })}
              <td className="n font-medium">{c.score ?? '–'}</td>
            </tr>
          </tbody>
        ))}
      </table>
      <p className="ev-note">
        The usual range for words{measures.some((m) => m.id === 'grade' && m.range) && ' and reading grade'} is the middle half of the ranking pages.{ranged && ` For the scored figures it runs from the lower quarter to the ${few ? 'highest' : 'second-highest'} page.`}
        {least && ' This older brief asks for a least number of headings only.'}
        {mainSets && ` Only the pages found for “${brief.keyword}” set the ranges.`} Headings are the subheadings, without the title.
      </p>
    </div>
  )
}
