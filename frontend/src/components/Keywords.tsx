import type { Brief, Result } from '@openoptimize/scorer'
import { termHint } from '@/lib/format'
import { countryName, type TargetKeyword } from '@/lib/keywords'
import type { Entity } from '@/lib/entities'
import { rangeText, TermBody, tierLabel, type ScoredTerm } from './Evidence'

const pagesText = (k: TargetKeyword) => {
  const n = `${k.pages} ${k.pages === 1 ? 'page' : 'pages'}`
  // A page kept through a rebuild is filed under the main keyword whichever search found it, so with
  // other keywords the main one says only how many pages it lists.
  if (k.main) return k.alone ? `${n} read.` : `${n} listed under it.`
  return `Its search added ${n}.`
}

/** Why a keyword shows no count, in plain words, and what gets one. Empty when it has a count. */
function noCount(k: TargetKeyword, canEdit: boolean): string {
  if (k.off) return `No count: it was left out of the terms, so its uses are not scored.${canEdit ? ' Use it again from Left out, under Terms.' : ''}`
  if (k.old) return `No count: this brief was built before keywords were kept as terms.${canEdit ? ' Rebuilding it, by changing its pages or adding a term, adds the count.' : ' A rebuild adds the count.'}`
  if (!k.term) return 'No count: it is not a term in this brief.'
  return ''
}

/**
 * The keywords the page targets, above the terms picked from the ranking pages: the main one
 * first, each with its uses against its range. Every number is the scorer's.
 */
export function KeywordRows({ keywords, terms, open }: { keywords: TargetKeyword[]; terms: ScoredTerm[]; open: (index: number) => void }) {
  const byId = new Map(terms.map((t) => [t.id, t]))
  return (
    <section className="flex-none px-4 pt-2" aria-labelledby="target-keywords">
      <h2 id="target-keywords" className="text-[12.5px] font-medium text-muted-foreground">{keywords.length === 1 ? 'Target keyword' : 'Target keywords'}</h2>
      <ul className="mt-1">
        {keywords.map((k, i) => {
          const scored = k.term ? byId.get(k.term.id) : undefined
          return (
            <li key={k.keyword}>
              <button data-opens={`keyword:${i}`} onClick={() => open(i)} aria-label={`${k.keyword}. ${scored ? termHint(scored) : 'No count.'}`} className="-mx-2 flex min-h-8 w-[calc(100%+1rem)] items-center gap-2.5 rounded-lg px-2 py-1 text-left hover:bg-muted">
                <span className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">{k.keyword}</span>
                {scored ? <span className="tag flex-none" data-status={scored.status}><b>{scored.count}/{rangeText(scored)}</b></span> : <span className="flex-none text-[12.5px] text-muted-foreground">No count</span>}
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** One target keyword: what it is, its checks if it is the main one, and its term's numbers. */
export function KeywordEvidence({ brief, result, keyword: k, terms, entity, canEdit, openTerm }: { brief: Brief; result: Result; keyword: TargetKeyword; terms: ScoredTerm[]; entity?: Entity; canEdit: boolean; openTerm: (id: string) => void }) {
  const byId = new Map(terms.map((t) => [t.id, t]))
  const kinds = new Map(brief.checks.map((c) => [c.id, c.kind]))
  const checks = k.main ? result.checks.filter((c) => kinds.get(c.id)?.startsWith('keyword_in_')) : []
  const term = k.term ? byId.get(k.term.id) : undefined
  // An older brief can hold the keyword as two terms (a singular and a plural). Each still scores, so the second is one click away.
  const twins = k.terms.slice(1).flatMap((t) => byId.get(t.id) ?? [])
  const renamed = term && term.term.toLowerCase() !== k.keyword.toLowerCase()
  return (
    <div className="ev">
      <h2 className="ev-title [overflow-wrap:anywhere]">{k.keyword}</h2>
      <p className="ev-sub [overflow-wrap:anywhere]">
        {k.main ? `Main keyword, searched in ${countryName(brief.locale.country)}.` : 'Also cover.'} {pagesText(k)}
        {term && <> {tierLabel[term.tier]}.</>}
        {renamed && <> Counted as "{term.term}".</>}
      </p>
      {term ? <TermBody brief={brief} term={term} checks={checks} entity={entity} /> : (
        <>
          <p className="ev-note [overflow-wrap:anywhere]">{noCount(k, canEdit)}{k.main && checks.length > 0 && ' The checks below still apply.'}</p>
          {checks.length > 0 && (
            <>
              <h3 className="ev-h">Checks</h3>
              <ul className="ev-checks mt-2!">
                {checks.map((c) => <li key={c.id} data-pass={c.pass}><span className="ev-dot" /><span className="sr-only">{c.pass ? 'Met: ' : 'Not met: '}</span>{c.label}</li>)}
              </ul>
            </>
          )}
        </>
      )}
      {twins.length > 0 && (
        <>
          <h3 className="ev-h">Also counted as</h3>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {twins.map((t) => (
              <button key={t.id} className="tag" data-opens={`term:${t.id}`} data-status={t.status} aria-label={`${t.term}. ${termHint(t)}`} onClick={() => openTerm(t.id)}>{t.term}<b>{t.count}/{rangeText(t)}</b></button>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
