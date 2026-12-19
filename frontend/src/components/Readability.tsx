// The readability guide: how long the draft's sentences run beside the ranking pages.
// The scorer measures both; this only words the figures. It is never scored.
import { LONG_SENTENCE, type Brief, type Reading } from '@openoptimize/scorer'

const words = (n: number) => `${n} ${n === 1 ? 'word' : 'words'}`

/** The draft's average sentence length, in whole words. */
export const averageOf = (r: Reading) => Math.round(r.average)
/** The draft's share of long sentences, as a whole percent. From the counts: 100 × 0.575 is not quite 57.5 in floating point. */
export const longOf = (r: Reading) => (r.sentences ? Math.round((100 * r.long) / r.sentences) : 0)

const span = (s: { min: number; max: number }, unit = '') => (s.min === s.max ? `${s.min}${unit}` : `${s.min}${unit} to ${s.max}${unit}`)

/** "Your sentences average 24 words; ranking pages 14 to 19". No range on a brief that has none. */
export function averageText(r: Reading, brief: Pick<Brief, 'reading'>): string {
  if (r.sentences === 0) return 'No sentences yet'
  const yours = `Your sentences average ${words(averageOf(r))}`
  return brief.reading ? `${yours}; ranking pages ${span(brief.reading.average)}` : yours
}

/** "Long sentences: 30% of yours; ranking pages 10% to 20%". */
export function longText(r: Reading, brief: Pick<Brief, 'reading'>): string {
  if (r.sentences === 0) return `Long sentences (over ${LONG_SENTENCE} words): none yet`
  const yours = `Long sentences (over ${LONG_SENTENCE} words): ${longOf(r)}% of yours`
  return brief.reading ? `${yours}; ranking pages ${span(brief.reading.long, '%')}` : yours
}

/** Whether the draft sits inside both of the pages' ranges. `null` when there is nothing to compare. */
export function withinRange(r: Reading, brief: Pick<Brief, 'reading'>): boolean | null {
  if (!brief.reading || r.sentences === 0) return null
  const a = averageOf(r)
  const l = longOf(r)
  const { average, long } = brief.reading
  return a >= average.min && a <= average.max && l >= long.min && l <= long.max
}

/** The short line under "Readability" in the panel. When only the long share is off, it says that one, so the dot's reason is in view. */
export function readabilitySummary(r: Reading, brief: Pick<Brief, 'reading'>): string {
  if (r.sentences === 0) return 'No sentences yet'
  const yours = `${words(averageOf(r))} a sentence`
  if (!brief.reading) return yours
  const { average, long } = brief.reading
  const a = averageOf(r)
  const l = longOf(r)
  const averageIn = a >= average.min && a <= average.max
  const longIn = l >= long.min && l <= long.max
  if (averageIn && !longIn) return `${l}% long sentences · pages ${span(long, '%')}`
  return `${yours} · pages ${span(average)}`
}

export function ReadabilityEvidence({ brief, reading }: { brief: Brief; reading: Reading }) {
  // Only the main keyword's pages set the range, so only they are listed.
  const pages = brief.competitors.filter((c) => !c.excluded && c.reading && c.reading.sentences > 0 && (!c.keyword || c.keyword === brief.keyword))
  const inside = withinRange(reading, brief)
  return (
    <div className="ev">
      <div className="ev-title">Readability</div>
      <div className="ev-sub">A guide only: it never changes the content score.</div>
      <div className="ev-parts">
        <div className="flex items-start gap-2">
          {inside !== null && <span className="ev-dot mt-1.5" data-pass={inside} />}
          <div className="grid gap-1.5">
            <div>{averageText(reading, brief)}.</div>
            <div>{longText(reading, brief)}.</div>
            {inside === false && <div className="font-medium">Your draft is outside where the middle half of the ranking pages sit.</div>}
          </div>
        </div>
        {!brief.reading && (
          <div className="ev-part-note">
            This brief has no range from the ranking pages. A range needs at least three of the main keyword's pages with paragraphs to read. Briefs built before the guide was added get one when they are rebuilt from Pages.
          </div>
        )}
      </div>
      {pages.length > 0 && (
        <div className="ev-parts">
          <div className="ev-part-top"><span>The ranking pages</span><span className="ev-calc">words a sentence · long</span></div>
          <ol className="ev-list mt-0!">
            {pages.map((c) => (
              <li key={c.url} style={{ gridTemplateColumns: '1.4em minmax(0, 9.5em) 1fr 3em' }}>
                <span className="ev-rank">{c.rank}</span>
                <a className="ev-name hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}>{c.domain}</a>
                <span className="ev-n">{c.reading!.average.toFixed(1)}</span>
                <span className="ev-n">{c.reading!.long}%</span>
              </li>
            ))}
          </ol>
          {brief.reading && <div className="ev-part-note">The range is the middle half of these pages, so a few run shorter or longer.</div>}
        </div>
      )}
      <p className="ev-note">
        A sentence ends at a full stop, question mark, exclamation mark or ellipsis followed by a space and a word that does not start in lower case, at a full-width stop, or at a line break.
        Only paragraphs are read: headings, list items, quotes and table cells are left out. Words are counted as the word count counts them.
        A long sentence has more than {LONG_SENTENCE} words.
      </p>
    </div>
  )
}
