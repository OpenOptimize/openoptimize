// Pages that should link to a page or a draft: they already use its title or keyword and don't link
// to it (decision 0208). The scorer finds them; they are looked for only once asked, as every page is read.
import { useState } from 'react'
import { Notice } from '@/components/Head'
import { shortAddress } from '@/lib/sites'
import type { Linker, Linkers as Found } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const SHOWN = 10
// What of the page or draft being linked to was found in the other page.
const FROM: Partial<Record<Linker['source'], string>> = { keyword: 'target keyword', title: 'title', h1: 'main heading', slug: 'address', search: 'search' }

export function Linkers({ load, home, draft = false }: { load: () => Promise<Found>; home: string; draft?: boolean }) {
  const [open, setOpen] = useState(false)
  const [all, setAll] = useState(false)
  const { data, error, fresh, reload } = useLoad(() => (open ? load() : Promise.resolve(null)), [open])
  const what = draft ? 'this draft' : 'this page'
  return (
    <details className="mt-5" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer font-medium">Pages that should link to {what}</summary>
      <p className="mt-0.5 text-[12.5px] text-muted-foreground">Pages that already use its title or keyword and don’t link to it.{draft && ' Looks at the draft as last saved.'}</p>
      {!open ? null : error ? <Notice tone="over">{error.message}<button type="button" className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>
        : !data || !fresh ? <p className="mt-2 text-muted-foreground" role="status">Looking through the pages…</p>
        : data.state === 'no_words' ? <p className="mt-2 text-muted-foreground">Nothing to look for: its title is one word or other pages have it too. Choose a target keyword.</p>
        : data.state === 'not_listed' ? <p className="mt-2 text-muted-foreground">This page can’t be linked to as it stands: it hasn’t been read, or it’s left out of search.</p>
        : data.state === 'ready' && (
          <>
            {data.read < data.listed && <p className="mt-2 text-[12.5px] text-muted-foreground">Looked at {data.read} of {data.listed} pages, the ones read so far.</p>}
            {data.matches.length === 0 ? <p className="mt-2 text-muted-foreground">No page read uses those words without linking here.</p> : (
              <ul className="box mt-2 divide-y">
                {data.matches.slice(0, all ? undefined : SHOWN).map((m) => <Match key={m.page} m={m} home={home} what={what} />)}
              </ul>
            )}
            {!all && data.matches.length > SHOWN && <button type="button" className="btn mt-2 w-full justify-center" onClick={() => setAll(true)}>Show {data.matches.length - SHOWN} more</button>}
          </>
        )}
    </details>
  )
}

function Match({ m, home, what }: { m: Linker; home: string; what: string }) {
  const at = m.sentence.indexOf(m.words)
  return (
    <li className="px-3 py-2.5">
      <a href={m.address} target="_blank" rel="noreferrer noopener" className="wrap-anywhere font-medium hover:underline">{m.title || shortAddress(m.address, home)}</a>
      <p className="mt-0.5 wrap-anywhere text-muted-foreground">
        {at < 0 ? m.sentence : <>{m.sentence.slice(0, at)}<mark className="rounded-xs bg-(--ok-bg) px-0.5 font-medium text-(--ok-fg)">{m.words}</mark>{m.sentence.slice(at + m.words.length)}</>}
      </p>
      <p className="mt-0.5 text-[12.5px] text-muted-foreground">
        Matches {what}’s {FROM[m.source] ?? 'name'}: “{m.phrase}”{m.impressions !== null && ` · ${m.impressions.toLocaleString('en-US')} ${m.impressions === 1 ? 'impression' : 'impressions'} in 3 months`}
      </p>
    </li>
  )
}
