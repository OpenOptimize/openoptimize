// The transparent part: why a term or the score is what it is.
import type { Brief, Result, Term, TermResult } from '@openoptimize/scorer'
import { ExternalLink, Info } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { pct, pts, shortDate } from '@/lib/format'
import { useSignedIn } from '@/lib/session'
import { originalOf, originalText, rangesSet, setBy } from '@/lib/targets'
import { isCustomWeights, splitFromWeights } from '@/lib/weights'
import { pagesWith, saliencePct, typeName, type Entity } from '@/lib/entities'
import { SiteIcon } from './SiteIcon'

export type ScoredTerm = Term & TermResult
export const tierLabel = { essential: 'Essential', important: 'Important', nice: 'Nice to have', longtail: 'Long tail' } as const
export const tiers = ['essential', 'important', 'nice', 'longtail'] as const
export const rangeText = (t: Pick<Term, 'min' | 'max'>) => (t.min === t.max ? `${t.min}` : `${t.min}–${t.max}`)

const signals = [
  ['prevalence', 'Pages', 'Share of the ranking pages that use it.'],
  ['specificity', 'Specificity', 'How particular it is to this topic, compared with everyday English.'],
  ['headings', 'Headings', 'Share of the ranking pages that use it in a title or subheading.'],
  ['relevance', 'Keyword match', 'Share of its words that are in your keyword.'],
] as const

/** A label with its explanation behind an "i": opens on hover, on a tap and from the keyboard. */
export function Explained({ label, children }: { label: string; children: ReactNode }) {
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

/** What the weight is made of: TF and IDF since builder 0.15.0, the four signals before it. */
function WeightParts({ term, pages }: { term: ScoredTerm; pages: number }) {
  const tfidf = term.tfidf
  return (
    <>
      <h3 className="ev-h">Weight</h3>
      {tfidf ? (
        <dl className="ev-rows">
          <div>
            <dt><Explained label="TF">Term frequency: how often the ranking pages use this term, averaged over every page read.</Explained></dt>
            <dd>{(tfidf.tf * 1000).toFixed(1)} per 1,000 words</dd>
          </div>
          <div>
            <dt><Explained label="IDF">Inverse document frequency: how rare this term is in everyday English. A higher number is rarer.</Explained></dt>
            <dd>{tfidf.idf.toFixed(1)}</dd>
          </div>
          <div>
            <dt><Explained label="In headings">Pages that use this term in their title or a subheading. It does not change the weight.</Explained></dt>
            <dd>{term.inHeadings} of {pages} pages</dd>
          </div>
        </dl>
      ) : (
        <div className="mt-2 grid gap-2.5">
          {signals.map(([key, label, about]) => (
            <div key={key}>
              <div className="ev-part-top"><span className="font-normal text-muted-foreground"><Explained label={label}>{about}</Explained></span><span className="ev-calc">{pct(term.signals[key])}</span></div>
              <span className="ev-bar"><i style={{ width: pct(term.signals[key]) }} /></span>
            </div>
          ))}
        </div>
      )}
    </>
  )
}

/** What to do about a term, in a few words, and what it is worth. */
export function nextStep(term: Pick<ScoredTerm, 'count' | 'min' | 'max' | 'gain'>): string {
  const need = term.count < term.min ? `Add ${term.min - term.count}${term.count ? ' more' : ''}` : term.count > term.max ? `Remove ${term.count - term.max}` : 'In range'
  // Points read as they do under Do next.
  const gain = pts(term.gain)
  return term.gain > 0 ? `${need} for ${gain} ${gain === '+1' ? 'point' : 'points'}` : need
}

/** What Google's Natural Language service says about a word. `pages` is shown for a word that is not a term, which has no Pages figure of its own. */
export function GoogleNlp({ entity, domains, pages }: { entity: Entity; domains: string[]; pages?: boolean }) {
  const top = entity.salience.indexOf(Math.max(...entity.salience))
  return (
    <section className="ev-box" aria-label="Google NLP">
      <h3 className="font-semibold">Google NLP</h3>
      <dl className="ev-rows mt-1!">
        <div>
          <dt><Explained label="Salience">How central the word is to a page, from 0 to 100%, as judged by Google's Natural Language API. This is the average over the pages that were read. It is not a Google Search figure.</Explained></dt>
          <dd>
            {saliencePct(entity.average)}
            {domains[top] && <span className="block text-[12px] text-muted-foreground">Highest {saliencePct(entity.salience[top] ?? 0)}, {domains[top]}</span>}
          </dd>
        </div>
        <div>
          <dt><Explained label="Entity type">What kind of thing the word is, as labelled by Google's Natural Language API. It can be wrong. It does not come from Google Search.</Explained></dt>
          <dd>{typeName(entity.type)}</dd>
        </div>
        {pages && (
          <div>
            <dt><Explained label="Pages">Ranking pages where Google's Natural Language API recognised this word.</Explained></dt>
            <dd>{pagesWith(entity)} of {domains.length}</dd>
          </div>
        )}
        <div>
          <dt>Wikipedia</dt>
          <dd>{entity.wikipedia ? <a className="underline underline-offset-2 [overflow-wrap:anywhere]" href={entity.wikipedia} target="_blank" rel="noreferrer noopener">{wikipediaTitle(entity.wikipedia)}<ExternalLink className="ml-1 inline size-3 align-[-1px]" aria-hidden /></a> : 'None'}</dd>
        </div>
      </dl>
    </section>
  )
}

/** "https://en.wikipedia.org/wiki/Baker%27s_yeast" as "Baker's yeast". */
function wikipediaTitle(url: string): string {
  const last = url.split('/').pop() ?? url
  try {
    return decodeURIComponent(last).replace(/_/g, ' ')
  } catch {
    return last.replace(/_/g, ' ')
  }
}

/** The pages the brief read, with a term's uses on each, Google's salience for it, or both. */
export function RankingPages({ brief, uses, entity }: { brief: Brief; uses?: number[]; entity?: Entity }) {
  const pages = brief.competitors.filter((c) => !c.excluded)
  return (
    <>
      <h3 className="ev-h">Ranking pages</h3>
      <table className="ev-table">
        <thead>
          <tr><th scope="col">Page</th>{uses && <th scope="col" className="n">Uses</th>}{entity && <th scope="col" className="n">Salience</th>}</tr>
        </thead>
        <tbody>
          {pages.map((c, i) => (
            <tr key={c.url} data-zero={uses ? (uses[i] ?? 0) === 0 : (entity?.salience[i] ?? 0) === 0}>
              <td><a className="ev-name block hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}><SiteIcon site={c.url} className="mr-1.5" />{c.domain}</a></td>
              {uses && <td className="n">{uses[i] ?? 0}</td>}
              {entity && <td className="n">{saliencePct(entity.salience[i] ?? 0)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

/** A term's numbers and where they come from. `checks` is the keyword checks, for the main target keyword. */
export function TermBody({ brief, term, entity, checks }: { brief: Brief; term: ScoredTerm; entity?: Entity; checks?: Result['checks'] }) {
  const pages = brief.competitors.filter((c) => !c.excluded)
  return (
    <>
      <dl className="ev-stats">
        <div>
          <dt><Explained label="Used">Uses in your draft. The first uses count most: you have {pct(term.credit)} of this term's coverage.</Explained></dt>
          <dd data-status={term.status}>{term.count}</dd>
        </div>
        <div>
          <dt>
            <Explained label="Target">
              {term.tier === 'longtail'
                ? 'Only a couple of pages use this phrase. The range runs up to the page that uses it most, adjusted for page length.'
                : term.added && term.usedBy === 0
                  ? 'You asked for this term and none of the pages use it, so the range is once or twice.'
                  : 'From the lower quartile of the pages that use it to the second highest, adjusted for page length.'}
            </Explained>
          </dt>
          <dd>{rangeText(term)}</dd>
        </div>
        <div><dt>Pages</dt><dd>{term.usedBy} of {pages.length}</dd></div>
        <div>
          <dt>
            <Explained label="Weight">
              {term.tier === 'longtail'
                ? 'How much the term counts in the score. Only a couple of pages use this phrase, so it has the lowest weight, 0.5.'
                : term.tfidf
                  ? "How much the term counts in the score, from 0.5 to 3.0: TF × IDF, compared with the brief's strongest term. Target keywords and terms you add count for at least 2.0."
                  : 'How much the term counts in the score, from 0.5 to 3.0.'}
            </Explained>
          </dt>
          <dd>{term.weight.toFixed(1)}</dd>
        </div>
      </dl>
      <p className="ev-sub mt-2.5!">{nextStep(term)}</p>
      {checks && checks.length > 0 && (
        <>
          <h3 className="ev-h">Checks</h3>
          <ul className="ev-checks mt-2!">
            {checks.map((c) => <li key={c.id} data-pass={c.pass}><span className="ev-dot" /><span className="sr-only">{c.pass ? 'Met: ' : 'Not met: '}</span>{c.label}</li>)}
          </ul>
        </>
      )}
      {entity && <GoogleNlp entity={entity} domains={pages.map((c) => c.domain)} />}
      <RankingPages brief={brief} uses={term.uses} entity={entity} />
      <WeightParts term={term} pages={pages.length} />
    </>
  )
}

/** "NLP" beside a term Google also recognises. */
export const NlpBadge = () => <span className="badge" title="Google NLP also recognises this term">NLP</span>

export function TermEvidence({ brief, term, entity }: { brief: Brief; term: ScoredTerm; entity?: Entity }) {
  const others = term.variants.filter((v) => v !== term.term)
  return (
    <div className="ev">
      <div className="flex items-center gap-2"><h2 className="ev-title min-w-0 [overflow-wrap:anywhere]">{term.term}</h2>{entity && <NlpBadge />}</div>
      <div className="ev-sub">
        {tierLabel[term.tier]}{term.added && ', added by you'}
        {others.length > 0 && <>, also counts {others.slice(0, 3).map((v) => `"${v}"`).join(', ')}</>}
      </div>
      <TermBody brief={brief} term={term} entity={entity} />
    </div>
  )
}

export function ScoreEvidence({ brief, result, target, canChange = false }: { brief: Brief; result: Result; target: number; canChange?: boolean }) {
  const w = result.weights
  const parts = [
    { key: 'Coverage', w: w.coverage, v: result.coverage, note: `${pct(result.coverage)} of the brief's terms covered, by weight.` },
    { key: 'Usage', w: w.usage, v: result.usage, note: `${pct(result.usage)} of terms used within their target range, by weight.` },
    { key: 'Structure', w: w.structure, v: result.structure, note: `${result.checks.filter((c) => c.pass).length} of ${result.checks.length} structure checks passed.` },
  ]
  const read = brief.competitors.filter((c) => !c.excluded)
  // Pages someone added by address: they count, but they were not found by the search.
  const own = read.filter((c) => c.added).length
  const skipped = brief.competitors.filter((c) => c.excluded && !c.excluded.startsWith('Not needed'))
  // A shared link's writer has no account, so How scores work is not theirs to open.
  const showRecipe = useSignedIn() !== null
  const split = isCustomWeights(w) ? splitFromWeights(w) : null
  return (
    <div className="ev">
      <div className="ev-title">Content score {result.score} of 100</div>
      <div className="ev-sub">Target {target}. {result.score >= target ? 'You are there.' : `${target - result.score} to go.`}</div>
      {/* The numbers only, no label: the split is the workspace's choice, not the writer's to worry about.
          The brief's own split, which can differ from the workspace's today if it changed since the build. */}
      {split && <p className="ev-part-note mt-1.5">This brief weights coverage {split.coverage}, usage {split.usage}, structure {split.structure}.</p>}
      <div className="ev-parts">
        {parts.map((p) => (
          <div key={p.key}>
            <div className="ev-part-top">
              <span>{p.key}</span>
              <span className="ev-calc">{Number((100 * p.w * p.v).toFixed(1))} of {Number((100 * p.w).toFixed(1))}</span>
            </div>
            <span className="ev-bar"><i style={{ width: pct(p.v) }} /></span>
            <div className="ev-part-note">{p.note}</div>
          </div>
        ))}
      </div>
      <ul className="ev-checks">
        {result.checks.map((c) => {
          const original = originalOf(brief.checks.find((b) => b.id === c.id))
          return (
            <li key={c.id} data-pass={c.pass}>
              <span className={original === undefined ? 'ev-dot' : 'ev-dot mt-1.5 self-start'} />
              {original === undefined ? c.label : <span>{c.label}<span className="block text-[12.5px] text-muted-foreground"><span className="font-medium text-foreground">{setBy(canChange)}.</span> {originalText(original)}</span></span>}
            </li>
          )
        })}
      </ul>
      <div className="ev-parts">
        <div className="ev-part-top"><span>How the ranking pages score</span><span className="ev-calc">same scorer</span></div>
        <ol className="ev-list mt-0!">
          {read.map((c) => (
            <li key={c.url}>
              <span className="ev-rank">{c.rank || '+'}</span>
              <a className="ev-name hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}><SiteIcon site={c.url} className="mr-1.5" />{c.domain}</a>
              <span className="ev-bar"><i style={{ width: `${c.score ?? 0}%` }} /></span>
              <span className="ev-n">{c.score ?? ''}</span>
            </li>
          ))}
        </ol>
        {rangesSet(brief) && <div className="ev-part-note">Against their own ranges, so they do not compare with a score against a range set for this brief.</div>}
        {skipped.length > 0 && (
          <div className="ev-part-note">
            Left out: {skipped.map((c) => `${c.added ? '' : `${c.rank}. `}${c.domain} (${c.excluded!.toLowerCase()})`).join('; ')}.
          </div>
        )}
      </div>
      <p className="ev-note">
        Built from {read.length - own} pages ranking for "{brief.keyword}" in {brief.locale.country} on {brief.locale.device}{own > 0 && ` and ${own} added by address (+)`}, fetched {shortDate(brief.fetchedAt)}.
        Builder {brief.builder}, scorer {result.scorer}. A typical page runs {brief.words.min.toLocaleString('en-AU')} to {brief.words.max.toLocaleString('en-AU')} words{brief.words.goal ? `, and the word goal ${canChange ? 'you set' : 'set for this brief'} is ${brief.words.goal.toLocaleString('en-AU')}` : ''}; word count is a guide and carries no weight.
      </p>
      {showRecipe && <p className="ev-note"><Link to="/how-scores-work" className="underline underline-offset-2 hover:text-foreground">How scores work</Link></p>}
    </div>
  )
}
