import type { Brief, Result } from '@openoptimize/scorer'
import { termHint } from '@/lib/format'
import { countryName, type TargetKeyword } from '@/lib/keywords'
import { rangeText } from './Evidence'

const pagesText = (n: number) => `${n} ${n === 1 ? 'page' : 'pages'} read from its search`

/**
 * The keywords the page targets, apart from the terms picked from the ranking
 * pages. Every number is the scorer's: uses come from its term results, and
 * the main keyword's checks are its own checks.
 */
export function KeywordsList({ brief, result, keywords, open }: { brief: Brief; result: Result; keywords: TargetKeyword[]; open: (termId: string) => void }) {
  const byId = new Map(result.terms.map((t) => [t.id, t]))
  const kinds = new Map(brief.checks.map((c) => [c.id, c.kind]))
  const checks = result.checks.filter((c) => kinds.get(c.id)?.startsWith('keyword_in_'))
  const main = keywords.filter((k) => k.main)
  const also = keywords.filter((k) => !k.main)

  const row = (k: TargetKeyword) => {
    const scored = k.term ? byId.get(k.term.id) : undefined
    return (
      <li key={k.keyword} className="mt-2">
        {k.term && scored ? (
          <button className="tag" data-status={scored.status} aria-label={`${k.keyword}. ${termHint({ ...k.term, count: scored.count })} Why this term`} onClick={() => open(k.term!.id)}>
            {k.keyword}<b>{scored.count}/{rangeText(k.term)}</b>
          </button>
        ) : (
          <span className="tag">{k.keyword}</span>
        )}
        <p className="mt-1 text-[12.5px] text-muted-foreground">
          {k.off ? 'Left out of the terms, so its uses are not scored. ' : !k.term ? (k.main ? 'Not counted as a term. The checks below look for all its words. ' : 'Not counted as a term. ') : ''}
          {pagesText(k.pages)}
        </p>
      </li>
    )
  }

  return (
    <div className="pb-2">
      <p className="mt-3 text-[12.5px] text-muted-foreground">
        <span className="font-medium text-foreground">Target keywords</span>, set when the brief was made. Searched in {countryName(brief.locale.country)}.
      </p>
      <section className="mt-3">
        <h3 className="text-[12.5px] font-medium">Main keyword</h3>
        <ul>{main.map(row)}</ul>
        {checks.length > 0 && (
          <ul className="ev-checks mt-2.5">
            {checks.map((c) => <li key={c.id} data-pass={c.pass}><span className="ev-dot" />{c.label}</li>)}
          </ul>
        )}
      </section>
      {also.length > 0 && (
        <section className="mt-4">
          <h3 className="flex items-baseline justify-between text-[12.5px] font-medium">Also cover<span className="font-normal text-muted-foreground">counted as terms</span></h3>
          <ul>{also.map(row)}</ul>
        </section>
      )}
    </div>
  )
}
