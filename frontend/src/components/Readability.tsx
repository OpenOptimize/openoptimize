// The readability guide: how long the draft's sentences run beside the ranking pages.
// The scorer measures them; this only words the figures as goals. It is never scored.
import { LONG_SENTENCE, type Brief, type Reading } from '@openoptimize/scorer'
import { SiteIcon } from './SiteIcon'

const words = (n: number) => `${n} ${n === 1 ? 'word' : 'words'}`

/** The draft's average sentence length, in whole words. */
export const averageOf = (r: Reading) => Math.round(r.average)
/** The draft's share of long sentences, as a whole percent. From the counts: 100 × 0.575 is not quite 57.5 in floating point. */
export const longOf = (r: Reading) => (r.sentences ? Math.round((100 * r.long) / r.sentences) : 0)

/** The draft's reading grade, as a whole number. */
export const gradeOf = (r: Reading) => Math.round(r.grade ?? 0)

const span = (s: { min: number; max: number }, unit = '') => (s.min === s.max ? `${s.min}${unit}` : `${s.min}${unit} to ${s.max}${unit}`)

/** Plain-writing goals for a brief with nothing from its ranking pages to compare with (decision 0092). */
const GENERAL = { average: 20, long: 25, grade: 9 } as const

type Guide = Pick<Brief, 'reading' | 'locale'>
export type ReadingCheck = { id: 'average' | 'long' | 'grade'; name: string; found: string; fix: string; pass: boolean; summary: string }

/**
 * Each figure as a goal: at or under the top of the ranking pages' range. Easier to read than
 * they are is never a fault, so there is no lower end. Empty while the draft has no sentences.
 */
export function readingChecks(r: Reading, brief: Guide): ReadingCheck[] {
  if (r.sentences === 0) return []
  const check = (id: ReadingCheck['id'], yours: number, name: (max: number) => string, unit: string, found: string, fix: string, summary: string): ReadingCheck => {
    const range = brief.reading?.[id]
    const max = range?.max ?? GENERAL[id]
    // One long sentence in hundreds rounds to 0%, which is still not none.
    const pass = id === 'long' && max === 0 ? r.long === 0 : yours <= max
    return { id, name: name(max), found: range ? `${found} Ranking pages: ${span(range, unit)}.` : found, fix: pass ? '' : fix, pass, summary }
  }
  const [average, long, grade] = [averageOf(r), longOf(r), gradeOf(r)]
  return [
    // The grade's formula was fitted to English.
    ...(brief.locale.language.toLowerCase().split('-')[0] === 'en' && r.grade !== undefined
      ? [check('grade', grade, (max) => `Reading grade is ${max} or lower`, '', `Yours is grade ${grade}.`, 'Use shorter sentences and plainer words', `Grade ${grade}`)]
      : []),
    check('average', average, (max) => `Sentences average ${words(max)} or fewer`, '', `Yours average ${average}.`, 'Split some sentences in two', `${words(average)} a sentence`),
    check('long', long, (max) => (max === 0 ? `No sentence is over ${LONG_SENTENCE} words` : `At most ${max}% of sentences are over ${LONG_SENTENCE} words`), '%', `${long}% of yours are.`, 'Split your longest sentences', `${long}% long sentences`),
  ]
}

/** The short line under "Readability" in the panel: the grade, or the first figure, then how many goals are met. */
export function readabilitySummary(r: Reading, brief: Guide): string {
  const checks = readingChecks(r, brief)
  if (!checks.length) return 'No sentences yet'
  return `${checks[0]!.summary} · ${checks.filter((c) => c.pass).length} of ${checks.length} met`
}

export function ReadabilityEvidence({ brief, reading }: { brief: Brief; reading: Reading }) {
  // Only the main keyword's pages set the range, so only they are listed.
  const pages = brief.competitors.filter((c) => !c.excluded && c.reading && c.reading.sentences > 0 && (!c.keyword || c.keyword === brief.keyword))
  const checks = readingChecks(reading, brief)
  const graded = pages.some((c) => c.reading!.grade !== undefined)
  return (
    <div className="ev">
      <div className="ev-title">Readability</div>
      <div className="ev-sub">A guide only: it never changes a score.</div>
      <div className="ev-parts">
        {checks.length === 0 && <div>No sentences yet.</div>}
        {checks.map((c) => (
          <div key={c.id} data-pass={c.pass}>
            <div className="ev-part-top"><span className="flex items-center gap-2"><span className="ev-dot" data-pass={c.pass} /><span className="sr-only">{c.pass ? 'Met: ' : 'Not met: '}</span>{c.name}</span></div>
            <div className="text-[13px]">{c.found}</div>
            {c.fix && <div className="mt-1 text-[13px] font-medium">{c.fix}</div>}
          </div>
        ))}
        {!brief.reading ? (
          <div className="ev-part-note">These are general goals. This brief has no figures from its ranking pages: fewer than three had paragraphs to read, or it was built before they were measured.</div>
        ) : checks.some((c) => c.id === 'grade') && !brief.reading.grade && (
          <div className="ev-part-note">The grade is a general goal. Rebuild the brief to compare it with the ranking pages.</div>
        )}
      </div>
      {pages.length > 0 && (
        <div className="ev-parts">
          <div className="ev-part-top"><span>The ranking pages</span><span className="ev-calc">{graded && 'grade · '}words a sentence · long</span></div>
          <ol className="ev-list mt-0!">
            {pages.map((c) => (
              <li key={c.url} style={{ gridTemplateColumns: graded ? '1.4em minmax(0, calc(9.5em + 24px)) 1fr 3em 3em' : '1.4em minmax(0, calc(9.5em + 24px)) 1fr 3em' }}>
                <span className="ev-rank">{c.rank || '+'}</span>
                <a className="ev-name hover:underline" href={c.url} target="_blank" rel="noreferrer noopener" title={c.title}><SiteIcon site={c.url} className="mr-1.5" />{c.domain}</a>
                {graded && <span className="ev-n">{c.reading!.grade ?? ''}</span>}
                <span className="ev-n">{c.reading!.average.toFixed(1)}</span>
                <span className="ev-n">{c.reading!.long}%</span>
              </li>
            ))}
          </ol>
          {brief.reading && <div className="ev-part-note">Each goal is the top of the range the middle half of these pages sit in.</div>}
        </div>
      )}
      <p className="ev-note">
        A sentence ends at a full stop, question mark, exclamation mark or ellipsis followed by a space and a word that does not start in lower case, at a full-width stop, or at a line break.
        Only paragraphs are read: headings, list items, quotes and table cells are left out. Words are counted as the word count counts them.
        A long sentence has more than {LONG_SENTENCE} words. The grade is Flesch-Kincaid: the US school year that would find the draft easy, from words a sentence and syllables a word. Syllables are counted by rule, so it can be out by a grade.
      </p>
    </div>
  )
}
