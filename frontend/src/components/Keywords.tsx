import type { Brief, Result } from '@openoptimize/scorer'
import { termHint } from '@/lib/format'
import { countryName, type TargetKeyword } from '@/lib/keywords'
import { rangeText } from './Evidence'

// A keyword can run to 120 characters, so its chip wraps inside the panel instead of running past it.
const WRAP = 'h-auto! min-h-[26px] max-w-full whitespace-normal! py-1 text-left'

const pagesText = (k: TargetKeyword) => {
  const n = `${k.pages} ${k.pages === 1 ? 'page' : 'pages'}`
  // A page kept through a rebuild is filed under the main keyword whichever search found it, so with
  // other keywords the main one says only how many pages it lists.
  if (k.main) return k.alone ? `${n} read.` : `${n} listed under it.`
  return `Its search added ${n}.`
}

/** Why a keyword shows no count, in plain words, and what gets one. Empty when it has a count. */
function noCount(k: TargetKeyword, canEdit: boolean): string {
  const checks = k.main ? ' The keyword checks below still apply.' : ''
  if (k.off) return `No count: it was left out of the terms, so its uses are not scored.${canEdit ? ' Use it again from Left out under Terms.' : ''}${checks} `
  if (k.old) return `No count: this brief was built before keywords were kept as terms.${canEdit ? ' Rebuilding it, by changing its pages or adding a term, adds the count.' : ' A rebuild adds the count.'}${checks} `
  if (!k.term) return `No count: it is not a term in this brief.${checks} `
  return ''
}

/**
 * The keywords the page targets, apart from the terms picked from the ranking
 * pages. Every number is the scorer's: uses come from its term results, and
 * the main keyword's checks are its own checks.
 */
export function KeywordsList({ brief, result, keywords, canEdit, open }: { brief: Brief; result: Result; keywords: TargetKeyword[]; canEdit: boolean; open: (termId: string) => void }) {
  const byId = new Map(result.terms.map((t) => [t.id, t]))
  const kinds = new Map(brief.checks.map((c) => [c.id, c.kind]))
  const checks = result.checks.filter((c) => kinds.get(c.id)?.startsWith('keyword_in_'))
  const main = keywords.filter((k) => k.main)
  const also = keywords.filter((k) => !k.main)

  const row = (k: TargetKeyword) => {
    // An older brief can hold the keyword as two terms (a singular and a plural); each one still scores, so each gets a chip.
    const drawn = k.terms.flatMap((t) => { const scored = byId.get(t.id); return scored ? [{ t, scored }] : [] })
    const chips = drawn.map(({ t, scored }, i) => {
      // Each chip says the words of the term it opens, so twins are told apart and a survivor keeps its own name.
      const label = t.term
      return (
        <button key={t.id} className={i > 0 ? `tag ${WRAP} ml-1.5` : `tag ${WRAP}`} data-opens={`keyword:${k.keyword}:${t.id}`} data-status={scored.status} aria-label={`${label}. ${termHint({ ...t, count: scored.count })} Why this term`} onClick={() => open(t.id)}>
          <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span><b className="flex-none">{scored.count}/{rangeText(t)}</b>
        </button>
      )
    })
    // A chip says its term's words; when those are not the keyword as typed, the keyword heads the row.
    const named = k.terms.some((t) => t.term.toLowerCase() === k.keyword.toLowerCase())
    return (
      <li key={k.keyword} className="mt-2">
        {chips.length > 0 && !named && <p className="mb-1 text-[12.5px] font-medium [overflow-wrap:anywhere]">{k.keyword}</p>}
        {chips.length > 0 ? chips : (
          <span className={`tag ${WRAP}`}><span className="min-w-0 [overflow-wrap:anywhere]">{k.keyword}</span></span>
        )}
        <p className="mt-1 text-[12.5px] text-muted-foreground [overflow-wrap:anywhere]">
          {noCount(k, canEdit)}{pagesText(k)}
        </p>
      </li>
    )
  }

  return (
    <div className="pb-2">
      <p className="mt-3 text-[12.5px] text-muted-foreground">
        <span className="font-medium text-foreground">Target keywords</span>, set when the brief was made, for {countryName(brief.locale.country)}.
      </p>
      <section className="mt-3">
        <h3 className="text-[12.5px] font-medium">Main keyword</h3>
        <ul>{main.map(row)}</ul>
        {checks.length > 0 && (
          <ul className="ev-checks mt-2.5">
            {checks.map((c) => <li key={c.id} data-pass={c.pass}><span className="ev-dot" /><span className="sr-only">{c.pass ? 'Met: ' : 'Not met: '}</span>{c.label}</li>)}
          </ul>
        )}
      </section>
      {also.length > 0 && (
        <section className="mt-4">
          <h3 className="flex items-baseline justify-between text-[12.5px] font-medium">Also cover{also.some((k) => k.term) && <span className="font-normal text-muted-foreground">counted as terms</span>}</h3>
          <ul>{also.map(row)}</ul>
        </section>
      )}
    </div>
  )
}
