import { useMemo, useState } from 'react'
import { blocksFromDoc, type Brief, type Result } from '@openoptimize/scorer'
import { Check, ExternalLink, Plus } from 'lucide-react'
import { isCustomWeights, weightsLine, pct, shortDate, shortDateTime, tierLabel, type ScoredTerm } from './format'
import { outlineOf, type Heading } from './outline'
import type { DraftSnapshot } from './types'

const statusText = {
  missing: 'Not used yet',
  low: 'Below range',
  ok: 'In range',
  over: 'Above range',
} as const

const signalLabel = {
  prevalence: 'Share of pages that use it',
  specificity: 'Specific to this topic',
  headings: 'Used in headings',
  relevance: 'Close to the keyword',
} as const

const signalOrder = ['prevalence', 'specificity', 'headings', 'relevance'] as const

/** What the weight is made of since builder 0.15.0. Older briefs show the four signals theirs came from. */
function TfIdf({ term, tfidf, pages }: { term: ScoredTerm; tfidf: NonNullable<ScoredTerm['tfidf']>; pages: number }) {
  const rows = [
    {
      label: 'Weight',
      value: term.weight.toFixed(1),
      note: term.tier === 'longtail'
        ? 'Lowest, as only a couple of pages use it'
        : 'TF × IDF against the strongest term, 0.5 to 3.0. Keywords and added terms get at least 2.0',
    },
    { label: 'TF', value: `${(tfidf.tf * 1000).toFixed(1)} per 1,000 words`, note: 'How often the ranking pages use it, on average' },
    { label: 'IDF', value: tfidf.idf.toFixed(1), note: 'How rare it is in everyday English. Higher is rarer' },
    { label: 'In headings', value: `${term.inHeadings} of ${pages} pages`, note: 'Does not change the weight' },
  ]
  return (
    <div className="ev-parts">
      {rows.map((row) => (
        <div key={row.label}>
          <div className="ev-part-top mb-0!">
            <span>{row.label}</span>
            <span className="ev-calc">{row.value}</span>
          </div>
          <div className="ev-part-note">{row.note}</div>
        </div>
      ))}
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
        {tierLabel[term.tier]}
        {term.added && ', added by you'}
        {others.length > 0 && <>, also counts {others.slice(0, 3).map((v) => `"${v}"`).join(', ')}</>}
      </div>
      <dl className="ev-stats">
        <div>
          <dt>Your Doc</dt>
          <dd data-status={term.status}>{term.count}</dd>
        </div>
        <div>
          <dt>Target range</dt>
          <dd>{term.min === term.max ? term.min : `${term.min} to ${term.max}`}</dd>
        </div>
        <div>
          <dt>Weight</dt>
          <dd>{term.weight.toFixed(1)}</dd>
        </div>
        <div>
          <dt>Used by</dt>
          <dd>
            {term.usedBy} of {pages.length}
          </dd>
        </div>
      </dl>
      <ol className="ev-list">
        {pages.map((c, i) => (
          <li key={c.url} data-zero={(term.uses[i] ?? 0) === 0}>
            <span className="ev-rank">{c.rank || '+'}</span>
            <a
              className="ev-name hover:underline"
              href={c.url}
              target="_blank"
              rel="noreferrer noopener"
              title={c.title}
            >
              {c.domain}
            </a>
            <span className="ev-bar">
              <i style={{ width: `${((term.uses[i] ?? 0) / top) * 100}%` }} />
            </span>
            <span className="ev-n">{term.uses[i] ?? 0}</span>
          </li>
        ))}
      </ol>
      <p className="ev-note">
        {statusText[term.status]}. The first uses count most: you have {pct(term.credit)} of this term’s coverage.
        {!term.tfidf && term.inHeadings > 0 && ` ${term.inHeadings} ranking pages put it in a heading.`}
      </p>
      {term.tfidf ? <TfIdf term={term} tfidf={term.tfidf} pages={pages.length} /> : <div className="ev-parts">
        <div className="ev-part-top">
          <span>Why it carries weight {term.weight.toFixed(1)}</span>
        </div>
        {signalOrder.map((key) => (
          <div key={key}>
            <div className="ev-part-top">
              <span className="font-normal text-(--muted-foreground)">{signalLabel[key]}</span>
              <span className="ev-calc">{pct(term.signals[key])}</span>
            </div>
            <span className="ev-bar">
              <i style={{ width: pct(term.signals[key]) }} />
            </span>
          </div>
        ))}
      </div>}
      {term.gain > 0 && <p className="ev-note">Getting this term into range is worth {term.gain.toFixed(1)} points.</p>}
    </div>
  )
}

/** Under a check on a range someone set for this brief: what the ranking pages gave, since the two scores do not compare. */
function ownRange(brief: Brief, id: string) {
  const check = brief.checks.find((c) => c.id === id)
  if (!check || !('original' in check) || check.original === undefined) return null
  const pages = check.original
  return (
    <span className="ev-part-note block">
      Set for this brief.{' '}
      {pages
        ? `Ranking pages: ${pages.max === undefined ? `${pages.min} or more` : `${pages.min} to ${pages.max}`}`
        : 'The ranking pages gave no range'}
    </span>
  )
}

export function ScoreEvidence({ brief, result, target }: { brief: Brief; result: Result; target: number }) {
  const w = result.weights
  const parts = [
    { key: 'Coverage', w: w.coverage, v: result.coverage, note: 'Weighted share of brief terms you have covered' },
    { key: 'Usage', w: w.usage, v: result.usage, note: 'Weighted share of terms inside their target range' },
    {
      key: 'Structure',
      w: w.structure,
      v: result.structure,
      note: `${result.checks.filter((c) => c.pass).length} of ${result.checks.length} structure checks passed`,
    },
  ]
  const read = brief.competitors.filter((c) => !c.excluded)
  const own = read.filter((c) => c.added).length

  return (
    <div className="ev">
      <div className="ev-title">Score {result.score} of 100</div>
      <div className="ev-sub">
        Target {target}. {result.score >= target ? 'You are there.' : `${target - result.score} to go.`}
      </div>
      {/* The numbers only, no label: the split is the workspace's choice, not the writer's to worry about. */}
      {isCustomWeights(result.weights) && <p className="ev-part-note mt-1.5">{weightsLine(result.weights)}</p>}
      <div className="ev-parts">
        {parts.map((p) => (
          <div key={p.key}>
            <div className="ev-part-top">
              <span>{p.key}</span>
              <span className="ev-calc">
                {p.w.toFixed(2)} × {pct(p.v)} = {(100 * p.w * p.v).toFixed(1)}
              </span>
            </div>
            <span className="ev-bar">
              <i style={{ width: pct(p.v) }} />
            </span>
            <div className="ev-part-note">{p.note}</div>
          </div>
        ))}
      </div>
      <ul className="ev-checks">
        {result.checks.map((c) => (
          <li key={c.id} data-pass={c.pass}>
            <span className="ev-dot" />
            <span>
              {c.label}
              {ownRange(brief, c.id)}
            </span>
          </li>
        ))}
      </ul>
      <div className="ev-parts">
        <div className="ev-part-top">
          <span>Your Doc now</span>
          <span className="ev-calc">{result.words.toLocaleString('en-AU')} words</span>
        </div>
        <div className="ev-part-note">
          {result.subheadings} subheadings · {result.paragraphs} paragraphs · {result.images} images
        </div>
      </div>
      <div className="ev-parts">
        <div className="ev-part-top">
          <span>How the ranking pages score</span>
          <span className="ev-calc">same scorer</span>
        </div>
        <ol className="ev-list mt-0!">
          {read.map((c) => (
            <li key={c.url}>
              <span className="ev-rank">{c.rank || '+'}</span>
              <a
                className="ev-name hover:underline"
                href={c.url}
                target="_blank"
                rel="noreferrer noopener"
                title={c.title}
              >
                {c.domain}
              </a>
              <span className="ev-bar">
                <i style={{ width: `${c.score ?? 0}%` }} />
              </span>
              <span className="ev-n">{c.score ?? ''}</span>
            </li>
          ))}
        </ol>
        {brief.checks.some((c) => 'original' in c && c.original !== undefined) && (
          <div className="ev-part-note">
            Against their own ranges, so they do not compare with a score against a range set for this brief.
          </div>
        )}
      </div>
      <p className="ev-note">
        Built from {read.length - own} pages ranking for “{brief.keyword}” in {brief.locale.country} on {brief.locale.device}{own > 0 && ` and ${own} added by address (+)`},
        fetched {shortDate(brief.fetchedAt)}. Scorer {result.scorer}. Typical length:{' '}
        {brief.words.min.toLocaleString('en-AU')}–{brief.words.max.toLocaleString('en-AU')} words.
        {brief.words.goal ? ` Word goal set for this brief: ${brief.words.goal.toLocaleString('en-AU')}.` : ''}
      </p>
    </div>
  )
}

export function OutlinePanel({
  brief,
  onInsertHeading,
}: {
  brief: Brief
  onInsertHeading: (level: 2 | 3, text: string) => Promise<void>
}) {
  const outline = useMemo(() => outlineOf(brief), [brief])
  const [inserted, setInserted] = useState<Set<string>>(() => new Set())
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [insertError, setInsertError] = useState('')

  const handleInsert = async (key: string, h: Heading) => {
    setBusyKey(key)
    setInsertError('')
    try {
      await onInsertHeading(h.level, h.text)
      setInserted((prev) => new Set(prev).add(key))
    } catch (err) {
      setInsertError(err instanceof Error ? err.message : 'Could not insert heading into the document.')
    } finally {
      setBusyKey(null)
    }
  }

  const row = (key: string, h: Heading) => (
    <li
      key={key}
      className="flex items-start gap-2 px-2.5 py-1.5"
      style={{ paddingLeft: h.level === 3 ? 20 : undefined }}
    >
      <span className={`min-w-0 flex-1 ${h.level === 3 ? 'text-(--muted-foreground)' : ''}`}>{h.text}</span>
      <button
        type="button"
        disabled={busyKey === key}
        className="oo-icon-btn flex-none"
        aria-label={inserted.has(key) ? `Inserted into Doc: ${h.text}` : `Insert heading into Doc: ${h.text}`}
        title={inserted.has(key) ? 'Inserted into Doc' : 'Insert heading into Doc'}
        onClick={() => void handleInsert(key, h)}
      >
        {inserted.has(key) ? <Check className="size-3.5" /> : <Plus className="size-3.5" />}
      </button>
    </li>
  )

  const questions = (title: string, sub: string, list: string[], id: string) =>
    list.length > 0 && (
      <section className="mt-4">
        <h3 className="font-medium">{title}</h3>
        <p className="ev-sub">{sub}</p>
        <ul className="oo-box mt-2 divide-y">{list.map((q, i) => row(`${id}-${i}`, { level: 2, text: q }))}</ul>
      </section>
    )

  return (
    <div className="ev">
      <div className="ev-title">Outline</div>
      <div className="ev-sub">
        Headings and questions from ranking pages. Click + to insert a heading into your Doc.
      </div>
      {insertError && (
        <p className="mt-2 text-[12px] text-(--over)" role="alert">
          {insertError}
        </p>
      )}
      {questions('Questions from the search', 'Shown in the search results for this brief.', outline.searched, 'q')}
      {questions('Questions the pages answer', 'Subheadings worded as questions.', outline.asked, 'a')}
      <section className="mt-4">
        <h3 className="font-medium">Headings on each page</h3>
        {!outline.kept ? (
          <p className="ev-sub">This brief was built before headings were kept.</p>
        ) : (
          <div className="mt-2 space-y-1.5">
            {outline.pages.map((p, i) => (
              <details key={p.url} className="oo-box" open={i === 0}>
                <summary className="flex cursor-pointer items-center gap-2 px-2.5 py-2 hover:bg-(--accent)">
                  <span className="w-4 flex-none text-right text-[11.5px] tabular-nums text-(--muted-foreground)">
                    {p.rank || '+'}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{p.domain}</span>
                    <span className="block truncate text-[11.5px] text-(--muted-foreground)" title={p.title}>
                      {p.title}
                    </span>
                  </span>
                  <span className="flex-none text-[11.5px] tabular-nums text-(--muted-foreground)">
                    {p.headings.length}
                  </span>
                </summary>
                {p.headings.length > 0 ? (
                  <ul className="divide-y border-t">{p.headings.map((h, n) => row(`${p.url}-${n}`, h))}</ul>
                ) : (
                  <p className="border-t px-2.5 py-2 text-(--muted-foreground)">No subheadings found on this page.</p>
                )}
              </details>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

export function ServerDraftPanel({
  draft,
  openUrl,
}: {
  draft: DraftSnapshot
  openUrl: string
}) {
  const blocks = useMemo(() => blocksFromDoc(draft.doc), [draft.doc])
  const updated = draft.updated ? shortDateTime(draft.updated) : ''

  return (
    <div className="ev">
      <div className="ev-title">Newer draft in OpenOptimize</div>
      <div className="ev-sub">
        {draft.words.toLocaleString('en-AU')} {draft.words === 1 ? 'word' : 'words'}
        {draft.score !== null ? ` · Score ${draft.score}` : ''}
        {updated ? ` · ${updated}` : ''}
      </div>
      <p className="mt-2 text-[12px] text-(--muted-foreground)">
        Copy anything you want to keep into your Google Doc, then choose <strong>Overwrite with this Doc</strong> to
        save.
      </p>
      <p className="mt-2">
        <a
          href={openUrl}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1 text-[12px] font-medium underline underline-offset-2 hover:text-(--brand)"
        >
          Open in OpenOptimize
          <ExternalLink className="size-3" aria-hidden="true" />
        </a>
      </p>
      {(draft.seo_title || draft.description) && (
        <dl className="oo-box mt-3 space-y-1.5 p-2.5 text-[12px] select-text">
          {draft.seo_title ? (
            <div>
              <dt className="font-medium">SEO title</dt>
              <dd>{draft.seo_title}</dd>
            </div>
          ) : null}
          {draft.description ? (
            <div>
              <dt className="font-medium">Meta description</dt>
              <dd>{draft.description}</dd>
            </div>
          ) : null}
        </dl>
      )}
      <div className="oo-box mt-3 space-y-2 p-2.5 select-text">
        {blocks.length === 0 ? (
          <p className="text-[12px] text-(--muted-foreground)">The draft saved in OpenOptimize is empty.</p>
        ) : (
          blocks.map((b, i) => {
            if (b.type === 'h1') {
              return (
                <h1 key={i} className="text-[14px] font-semibold leading-snug">
                  {b.text}
                </h1>
              )
            }
            if (b.type === 'h2') {
              return (
                <h2 key={i} className="text-[13px] font-semibold leading-snug">
                  {b.text}
                </h2>
              )
            }
            if (b.type === 'h3') {
              return (
                <h3 key={i} className="text-[12.5px] font-medium leading-snug">
                  {b.text}
                </h3>
              )
            }
            if (b.type === 'li') {
              return (
                <p key={i} className="relative pl-3 text-[12px] leading-relaxed whitespace-pre-line">
                  <span className="absolute left-0 text-(--muted-foreground)" aria-hidden="true">
                    •
                  </span>
                  {b.text}
                </p>
              )
            }
            if (b.type === 'quote') {
              return (
                <blockquote key={i} className="border-l-2 pl-2.5 text-[12px] italic text-(--muted-foreground)">
                  {b.text}
                </blockquote>
              )
            }
            if (b.type === 'image') {
              return (
                <p key={i} className="text-[11.5px] italic text-(--muted-foreground)">
                  [Image]
                </p>
              )
            }
            return (
              <p key={i} className="text-[12px] leading-relaxed whitespace-pre-line">
                {b.text}
              </p>
            )
          })
        )}
      </div>
    </div>
  )
}
