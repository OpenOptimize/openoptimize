// The transparent part: why a term or the score is what it is.
import type { Brief, Result, Term, TermResult } from '@openoptimize/scorer'
import { Info } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { pct, shortDate } from '@/lib/format'
import { useSignedIn } from '@/lib/session'
import { isCustomWeights, splitFromWeights } from '@/lib/weights'

export type ScoredTerm = Term & TermResult
export const tierLabel = { essential: 'Essential', important: 'Important', nice: 'Nice to have', longtail: 'Long tail' } as const
export const tiers = ['essential', 'important', 'nice', 'longtail'] as const
export const rangeText = (t: Pick<Term, 'min' | 'max'>) => (t.min === t.max ? `${t.min}` : `${t.min}–${t.max}`)

const statusText = { missing: 'Not used yet', low: 'Below range', ok: 'In range', over: 'Above range' } as const
const signalLabel = { prevalence: 'Share of pages that use it', specificity: 'Specific to this topic', headings: 'Used in headings', relevance: 'Close to the keyword' } as const
const signalOrder = ['prevalence', 'specificity', 'headings', 'relevance'] as const

/** A label with its explanation behind an "i": opens on hover, on a tap and from the keyboard. */
function Explained({ label, children }: { label: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1">
      {label}
      <Popover>
        <PopoverTrigger openOnHover delay={300} render={<button type="button" aria-label={`About ${label}`} className="-m-1 grid size-6 place-items-center rounded-full text-muted-foreground hover:text-foreground" />}><Info className="size-3.5" /></PopoverTrigger>
        <PopoverContent data-explains side="top" className="w-64 px-2.5 py-1.5 text-[12.5px] font-normal">{children}</PopoverContent>
      </Popover>
    </span>
  )
}

/** What the weight is made of since builder 0.15.0. Older briefs show the four signals theirs came from. */
function TfIdf({ term, tfidf, pages }: { term: ScoredTerm; tfidf: NonNullable<Term['tfidf']>; pages: number }) {
  return (
    <div className="ev-parts">
      <div className="ev-part-top mb-0!">
        <Explained label="Weight">
          {term.tier === 'longtail'
            ? 'Only a couple of pages use this phrase, so it has the lowest weight, 0.5.'
            : "TF × IDF, compared with the brief's strongest term, on a scale from 0.5 to 3.0. Target keywords and terms you add count for at least 2.0."}
        </Explained>
        <span className="ev-calc">{term.weight.toFixed(1)}</span>
      </div>
      <div className="ev-part-top mb-0!">
        <Explained label="TF">Term frequency: how often the ranking pages use this term, averaged over every page read.</Explained>
        <span className="ev-calc">{(tfidf.tf * 1000).toFixed(1)} per 1,000 words</span>
      </div>
      <div className="ev-part-top mb-0!">
        <Explained label="IDF">Inverse document frequency: how rare this term is in everyday English. A higher number is rarer.</Explained>
        <span className="ev-calc">{tfidf.idf.toFixed(1)}</span>
      </div>
      <div className="ev-part-top mb-0!">
        <Explained label="In headings">Pages that use this term in their title or a subheading. It does not change the weight.</Explained>
        <span className="ev-calc">{term.inHeadings} of {pages} pages</span>
      </div>
    </div>
  )
}

export function TermEvidence({ brief, term }: { brief: Brief; term: ScoredTerm }) {
  const pages = brief.competitors.filter((c) => !c.excluded)
  const top = Math.max(...term.uses, term.count, 1)
  const others = term.variants.filter((v) => v !== term.term)
  return (
    <div className="ev">
      <div className="ev-title">{term.term}</div>
      <div className="ev-sub">
        {tierLabel[term.tier]}{term.added && ', added by you'}
        {others.length > 0 && <>, also counts {others.slice(0, 3).map((v) => `"${v}"`).join(', ')}</>}
      </div>
      <dl className="ev-stats">
        <div><dt>Your draft</dt><dd data-status={term.status}>{term.count}</dd></div>
        <div><dt>Target range</dt><dd>{term.min === term.max ? term.min : `${term.min} to ${term.max}`}</dd></div>
        <div><dt>Weight</dt><dd>{term.weight.toFixed(1)}</dd></div>
        <div><dt>Used by</dt><dd>{term.usedBy} of {pages.length}</dd></div>
      </dl>
      <ol className="ev-list">
        {pages.map((c, i) => (
          <li key={c.url} data-zero={(term.uses[i] ?? 0) === 0}>
            <span className="ev-rank">{c.rank}</span>
            <a className="ev-name hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}>{c.domain}</a>
            <span className="ev-bar"><i style={{ width: `${((term.uses[i] ?? 0) / top) * 100}%` }} /></span>
            <span className="ev-n">{term.uses[i] ?? 0}</span>
          </li>
        ))}
      </ol>
      <p className="ev-note">
        {statusText[term.status]}. {term.tier === 'longtail'
          ? 'Only a couple of pages use this phrase, so it sits in the long tail at the lowest weight. The range runs up to the page that uses it most, adjusted for page length.'
          : term.added && term.usedBy === 0
            ? 'You asked for this term and none of the pages use it, so the range is once or twice.'
            : 'The range runs from the lower quartile of the pages that use it to the second highest, adjusted for page length.'}
        {!term.tfidf && term.inHeadings > 0 && ` ${term.inHeadings} put it in a heading.`} The first uses count most: you have {pct(term.credit)} of this term's coverage.
      </p>
      {term.tfidf ? <TfIdf term={term} tfidf={term.tfidf} pages={pages.length} /> : <div className="ev-parts">
        <div className="ev-part-top"><span>Why it carries weight {term.weight.toFixed(1)}</span></div>
        {signalOrder.map((key) => (
          <div key={key}>
            <div className="ev-part-top"><span className="font-normal text-muted-foreground">{signalLabel[key]}</span><span className="ev-calc">{pct(term.signals[key])}</span></div>
            <span className="ev-bar"><i style={{ width: pct(term.signals[key]) }} /></span>
          </div>
        ))}
      </div>}
      {term.gain > 0 && <p className="ev-note">Getting this term into range is worth {term.gain.toFixed(1)} points.</p>}
    </div>
  )
}

export function ScoreEvidence({ brief, result, target }: { brief: Brief; result: Result; target: number }) {
  const w = result.weights
  const parts = [
    { key: 'Coverage', w: w.coverage, v: result.coverage, note: 'Weighted share of brief terms you have covered' },
    { key: 'Usage', w: w.usage, v: result.usage, note: 'Weighted share of terms inside their target range' },
    { key: 'Structure', w: w.structure, v: result.structure, note: `${result.checks.filter((c) => c.pass).length} of ${result.checks.length} structure checks passed` },
  ]
  const read = brief.competitors.filter((c) => !c.excluded)
  const skipped = brief.competitors.filter((c) => c.excluded && !c.excluded.startsWith('Not needed'))
  // A shared link's writer has no account, so How scores work is not theirs to open.
  const showRecipe = useSignedIn() !== null
  const split = isCustomWeights(w) ? splitFromWeights(w) : null
  return (
    <div className="ev">
      <div className="ev-title">Score {result.score} of 100</div>
      <div className="ev-sub">Target {target}. {result.score >= target ? 'You are there.' : `${target - result.score} to go.`}</div>
      {/* The numbers only, no label: the split is the workspace's choice, not the writer's to worry about.
          The brief's own split, which can differ from the workspace's today if it changed since the build. */}
      {split && <p className="ev-part-note mt-1.5">This brief weights coverage {split.coverage}, usage {split.usage}, structure {split.structure}.</p>}
      <div className="ev-parts">
        {parts.map((p) => (
          <div key={p.key}>
            <div className="ev-part-top">
              <span>{p.key}</span>
              <span className="ev-calc">{p.w.toFixed(2)} × {pct(p.v)} = {(100 * p.w * p.v).toFixed(1)}</span>
            </div>
            <span className="ev-bar"><i style={{ width: pct(p.v) }} /></span>
            <div className="ev-part-note">{p.note}</div>
          </div>
        ))}
      </div>
      <ul className="ev-checks">
        {result.checks.map((c) => <li key={c.id} data-pass={c.pass}><span className="ev-dot" />{c.label}</li>)}
      </ul>
      <div className="ev-parts">
        <div className="ev-part-top"><span>How the ranking pages score</span><span className="ev-calc">same scorer</span></div>
        <ol className="ev-list mt-0!">
          {read.map((c) => (
            <li key={c.url}>
              <span className="ev-rank">{c.rank}</span>
              <a className="ev-name hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}>{c.domain}</a>
              <span className="ev-bar"><i style={{ width: `${c.score ?? 0}%` }} /></span>
              <span className="ev-n">{c.score ?? ''}</span>
            </li>
          ))}
        </ol>
        {skipped.length > 0 && (
          <div className="ev-part-note">
            Left out: {skipped.map((c) => `${c.rank}. ${c.domain} (${c.excluded!.toLowerCase()})`).join('; ')}.
          </div>
        )}
      </div>
      <p className="ev-note">
        Built from {read.length} pages ranking for "{brief.keyword}" in {brief.locale.country} on {brief.locale.device}, fetched {shortDate(brief.fetchedAt)}.
        Builder {brief.builder}, scorer {result.scorer}. A typical page runs {brief.words.min.toLocaleString('en-AU')} to {brief.words.max.toLocaleString('en-AU')} words; word count is a guide and carries no weight.
      </p>
      {showRecipe && <p className="ev-note"><Link to="/how-scores-work" className="underline underline-offset-2 hover:text-foreground">How scores work</Link></p>}
    </div>
  )
}
