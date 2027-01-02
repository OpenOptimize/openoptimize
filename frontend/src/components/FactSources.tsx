// Where the facts in the AI search score came from: what was asked, what each answer said, and the
// pages the answers cited. A cited page is one the answer pointed to, never the source of a fact.
import type { Brief } from '@openoptimize/scorer'
import { ChevronDown, ExternalLink } from 'lucide-react'
import { citedBy, howFound, plainAnswer, shownAddress, type Asking, type HowFound as Found, type Quote, type SaidFact } from '@/lib/answers'
import { shortDate } from '@/lib/format'
import { countryName } from '@/lib/keywords'
import { SiteIcon } from './SiteIcon'

const list = (names: string[]) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`)
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

function asking({ wanted, answered }: Asking): string {
  if (wanted === null) return answered ? 'Shown with the search' : 'Could not be read'
  if (answered === wanted) return count(answered, 'answer')
  return wanted === 1 ? 'No answer' : `${answered || 'None'} of ${wanted} answers came back`
}

function when(brief: Brief, { answers, dated, from, to }: Found): string {
  if (!from || !to) return Number.isNaN(Date.parse(brief.fetchedAt)) ? '' : `The brief was built on ${shortDate(brief.fetchedAt)}.`
  const [first, last] = [shortDate(from), shortDate(to)]
  const days = first === last ? first : `${first} to ${last}`
  if (dated === answers) return `The answers are from ${days}.`
  const rest = answers - dated
  return `${count(dated, 'answer')} ${dated === 1 ? 'is' : 'are'} from ${days}. The other${rest === 1 ? ' has' : `s (${rest}) have`} no date.`
}

/** What was asked, of whom, how often and when, and what makes a fact. Nothing for a brief with no answers to explain. */
export function HowFound({ brief }: { brief: Brief }) {
  const found = howFound(brief)
  const { engines, answers } = found
  if (engines.length === 0) return null
  return (
    <details className="box group mt-3 overflow-hidden">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-[13px] font-medium hover:bg-accent [&::-webkit-details-marker]:hidden">
        <span className="flex-1">How these facts were found</span>
        <ChevronDown className="size-3.5 flex-none text-muted-foreground group-open:rotate-180" aria-hidden />
      </summary>
      <div className="border-t px-3 py-2.5 text-[13px]">
        <p className="[overflow-wrap:anywhere]">The question was “{brief.keyword}”, in {countryName(brief.locale.country)}. {when(brief, found)}</p>
        <dl className="ev-rows">
          {engines.map((e) => <div key={e.engine}><dt>{e.engine}</dt><dd>{asking(e)}</dd></div>)}
        </dl>
        <p className="mt-2">{answers === 0 ? 'No answers came back.' : `${count(answers, 'answer')} came back. Only facts given by at least two answers are used.`}</p>
      </div>
    </details>
  )
}

function Words({ quote }: { quote: Quote }) {
  if (!quote.exact) {
    return (
      <>
        <p className="mt-1">{quote.text}</p>
        <p className="mt-0.5 text-[12.5px] text-muted-foreground">Put together from parts of the answer, such as a heading and the point under it. Not its exact words.</p>
      </>
    )
  }
  return (
    <>
      <blockquote className="mt-1">“{quote.text}”</blockquote>
      {quote.under.length > 0 && <p className="mt-0.5 text-[12.5px] text-muted-foreground">Listed under: {quote.under.join(', ')}</p>}
    </>
  )
}

/** The answers behind a point, under each fact it groups. A fact is named unless it is the only one and the `lead` already on show. */
export function PointAnswers({ id, lead, facts }: { id: string; lead: string; facts: SaidFact[] }) {
  return (
    <div id={id}>
      {facts.map(({ fact, said }) => (
        <div key={fact} className="mt-2">
          {(facts.length > 1 || fact !== lead) && <p className="text-[13px] font-medium [overflow-wrap:anywhere]">{fact}</p>}
          <Answers fact={fact} said={said} />
        </div>
      ))}
    </div>
  )
}

/** The answers that said one fact: each one's engine, what it said, and the pages it cited. */
function Answers({ fact, said }: SaidFact) {
  return (
    <ul className="box mt-2 divide-y text-[13px]" aria-label={`Answers that said: ${fact}`}>
      {said.map((a) => (
        <li key={a.id} className="px-3 py-2.5 [overflow-wrap:anywhere]">
          <div className="font-medium">{a.engine}{a.n !== null && <span className="font-normal text-muted-foreground"> · answer {a.n}</span>}</div>
          {a.quote && <Words quote={a.quote} />}
          {a.cited.length > 0 ? (
            <>
              <div className="mt-2 text-[12.5px] text-muted-foreground">{a.cited.length === 1 ? 'Page this answer cited' : 'Pages this answer cited'}</div>
              <ul className="mt-1 grid gap-1.5">
                {a.cited.map((c) => (
                  <li key={c.url}>
                    <a className="block" href={c.url} target="_blank" rel="noreferrer noopener">
                      <SiteIcon site={c.url} className="mr-1.5" /><span className="underline underline-offset-2">{c.title || shownAddress(c.url)}</span><ExternalLink className="ml-1 inline size-3 align-[-1px]" aria-hidden />
                      {c.title && <span className="block text-[12px] text-muted-foreground">{shownAddress(c.url)}</span>}
                    </a>
                  </li>
                ))}
              </ul>
            </>
          ) : <div className="mt-2 text-[12.5px] text-muted-foreground">This answer cited no pages.</div>}
          {a.text && (
            <details className="mt-2">
              <summary className="cursor-pointer text-[12.5px] text-muted-foreground hover:text-foreground">The whole answer</summary>
              <div className="mt-1 whitespace-pre-wrap">{plainAnswer(a.text)}</div>
            </details>
          )}
        </li>
      ))}
    </ul>
  )
}

/** "Cited by ChatGPT and AI Mode" on a ranking page, or nothing. */
export function CitedBy({ brief, url }: { brief: Brief; url: string }) {
  const engines = citedBy(brief, url)
  return engines.length > 0 && <span className="block text-[12.5px] text-muted-foreground">Cited by {list(engines)}</span>
}
