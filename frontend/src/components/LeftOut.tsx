// The words the builder let go, each with its reason, and the terms a person left out themselves (decision 0102).
import { useRef, useState } from 'react'
import type { Brief } from '@openoptimize/scorer'
import { outReason } from '@/lib/entities'
import { uncover } from '@/lib/uncover'
import { Explained } from './Evidence'
import { Input } from './ui/input'

export type LeftOutControl = {
  busy: boolean
  /** What went wrong with the last change, in words. */
  error: string
  /** Adds the words in one rebuild. Gives whether it was taken. */
  add: (words: string[]) => Promise<boolean>
  useAgain: (term: string) => Promise<boolean>
  /** Said beside the button, such as what Google's data does on a rebuild. */
  note?: string
}

/** The longest term the server takes. The pages can hold a longer word, such as a web address. */
export const MAX_TERM = 120
const tooLong = (term: string) => [...term].length > MAX_TERM

type Row = { term: string; pages: number; out: string }

/** Everything left out: the person's own first, then the builder's in the order it saved, most useful first. */
export const leftOutOf = (brief: Brief): Row[] => [
  ...(brief.off ?? []).map((t) => ({ term: t.term, pages: t.usedBy, out: 'off' })),
  ...(brief.dropped ?? []),
]

type Props = {
  brief: Brief
  search: string
  onSearch: (text: string) => void
  ticked: ReadonlySet<string>
  onTick: (ticked: ReadonlySet<string>) => void
  /** Missing for people who can only read: they see the words and the reasons. */
  control?: LeftOutControl
}

export function LeftOut({ brief, search, onSearch, ticked, onTick, control }: Props) {
  const [failed, setFailed] = useState(false)
  const scroller = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLInputElement>(null)
  const all = leftOutOf(brief)
  const words = search.toLowerCase().replace(/\s+/g, ' ').trim()
  const rows = all.filter((r) => r.term.toLowerCase().includes(words) || outReason(r.out)[0].toLowerCase().includes(words))
  // Selections stay while a search hides them, and go once the word is no longer left out.
  const picked = (brief.dropped ?? []).filter((r) => ticked.has(r.term) && !tooLong(r.term)).map((r) => r.term)
  const reasons = [...new Set(all.map((r) => r.out))]

  const flip = (term: string) => {
    const next = new Set(ticked)
    if (!next.delete(term)) next.add(term)
    onTick(next)
  }
  const add = async () => setFailed(!(await control!.add(picked)))
  const useAgain = async (term: string) => {
    const done = await control!.useAgain(term)
    setFailed(!done)
    // The row goes, and the button that had focus with it.
    // With the last one the list goes too, which leaves the search box.
    if (done) requestAnimationFrame(() => (scroller.current ?? box.current)?.focus())
  }
  return (
    <>
      <div className="flex flex-none flex-wrap items-center gap-2">
        <Input ref={box} type="search" aria-label="Search words left out" placeholder="Search words or reasons" value={search} onChange={(e) => onSearch(e.target.value)} className="h-8 min-w-0 flex-1 max-sm:basis-full sm:max-w-72" />
        <span className="text-[12.5px] tabular-nums text-muted-foreground" role="status">{words ? `${rows.length} of ${all.length} words` : `${all.length} ${all.length === 1 ? 'word' : 'words'}`}{picked.length > 0 && `, ${picked.length} selected`}</span>
        {control && brief.dropped && (
          <button type="button" className="btn ml-auto" disabled={control.busy || picked.length === 0} aria-describedby="left-out-note" onClick={() => void add()}>
            {picked.length > 1 ? `Add ${picked.length} terms` : 'Add term'}
          </button>
        )}
      </div>
      {control && failed && control.error && <p className="flex-none text-[12.5px] text-over" role="alert">{control.error}</p>}
      {control && brief.dropped && (
        <p id="left-out-note" className="flex-none text-[12.5px] text-muted-foreground">
          {`Select the words you want. Adding them rebuilds the brief once, from the same pages. No new search.${control.note ? ` ${control.note}` : ''}`}
        </p>
      )}
      {!brief.dropped && <p className="flex-none text-muted-foreground">This brief is from an older version, so excluded words aren’t listed.{control && ' Rebuild it to see them.'}</p>}
      {all.length > 0 && (
        <div ref={scroller} className="relative min-h-0 flex-auto overflow-auto overscroll-contain" tabIndex={0} role="region" aria-label="Words left out"
          onFocus={({ currentTarget, target }) => { if (target !== currentTarget) requestAnimationFrame(() => uncover(currentTarget, target)) }}>
          <table className="ev-table wide-table mt-0! min-w-0!">
            <thead>
              <tr>
                <th scope="col">Word</th>
                <th scope="col" className="n">Pages</th>
                <th scope="col">
                  <Explained label="Reason">
                    <span className="block max-h-[45vh] overflow-y-auto" tabIndex={0}>
                      {reasons.map((r) => <span key={r} className="mb-1.5 block last:mb-0"><b className="font-semibold">{outReason(r)[0]}.</b> {outReason(r)[1]}</span>)}
                    </span>
                  </Explained>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const own = r.out === 'off'
                return (
                  <tr key={`${r.out} ${r.term}`}>
                    <th scope="row" className="[overflow-wrap:anywhere]">
                      {control && !own && !tooLong(r.term)
                        ? <label className="flex cursor-pointer items-start gap-2 font-medium text-foreground"><input type="checkbox" className="mt-0.5 size-4 flex-none accent-(--brand)" checked={ticked.has(r.term)} disabled={control.busy} onChange={() => flip(r.term)} />{r.term}</label>
                        : <span className="font-medium text-foreground">{r.term}</span>}
                    </th>
                    <td className="n">{r.pages}</td>
                    <td>
                      <span className="mr-2">{outReason(r.out)[0]}</span>
                      {control && !own && tooLong(r.term) && <span className="text-muted-foreground">Too long to add</span>}
                      {control && own && <button type="button" className="whitespace-nowrap font-medium text-foreground underline underline-offset-2" disabled={control.busy} aria-label={`Use ${r.term} again`} onClick={() => void useAgain(r.term)}>Use again</button>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {rows.length === 0 && <p className="py-4 text-muted-foreground">No word matches "{search.trim()}".</p>}
        </div>
      )}
    </>
  )
}
