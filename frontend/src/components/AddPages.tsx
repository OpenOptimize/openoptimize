import { useId, useState, type ReactNode } from 'react'
import { MAX_ADDRESS, readAddresses } from '@/lib/addresses'

export type AddedPage = { url: string; domain: string; title?: string; note?: ReactNode }

export const domainOf = (url: string) => {
  try { return new URL(url).hostname } catch { return url }
}

/** The pages people added by address, each with a checkbox, and a box to add more. `listed` is every page already there to select. */
export function AddPages({ pages, listed, picked, onFlip, onAdd, onTyping, busy }: {
  pages: AddedPage[]
  listed: string[]
  picked: ReadonlySet<string>
  onFlip: (url: string) => void
  /** New addresses to list, and every address to select: the new ones and those listed already. */
  onAdd: (added: string[], tick: string[]) => void
  /** Whether an address is typed but not added, so a build does not quietly leave it out. */
  onTyping: (typing: boolean) => void
  busy: boolean
}) {
  const [text, setTyped] = useState('')
  const setText = (next: string) => { setTyped(next); onTyping(Boolean(next.trim())) }
  const [said, setSaid] = useState<{ text: string; wrong: boolean } | null>(null)
  const id = useId()
  const add = () => {
    if (!text.trim() || busy) return
    const { added, repeats, wrong, long } = readAddresses(text, listed)
    if (added.length || repeats.length) onAdd(added, [...added, ...repeats])
    // What could not be read stays in the box, to be put right.
    setText([...wrong, ...long].join('\n'))
    setSaid(wrong.length || long.length
      ? { wrong: true, text: [
        wrong.length ? `Not a public web address: ${wrong.join(', ')}` : '',
        ...long.map((address) => `Too long, at more than ${MAX_ADDRESS.toLocaleString('en-AU')} characters: ${address.slice(0, 60)}…`),
      ].filter(Boolean).join(' ') }
      : { wrong: false, text: [added.length ? `${added.length} added.` : '', repeats.length ? `${repeats.length} already in the list, so ${repeats.length === 1 ? 'it is' : 'they are'} selected.` : ''].filter(Boolean).join(' ') })
  }
  return (
    <section className="mt-6" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="font-semibold">Add your own pages</h2>
      <p id={`${id}-hint`} className="mt-0.5 text-[12.5px] text-muted-foreground">For a page the search did not list. Each counts like any other selected page. One address a line.</p>
      {pages.length > 0 && (
        <ul className="box mt-2.5 divide-y" aria-label="Pages added by you">
          {pages.map((p) => (
            <li key={p.url}>
              <label className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-accent">
                <input type="checkbox" className="size-4 flex-none accent-(--brand)" checked={picked.has(p.url)} disabled={busy} onChange={() => onFlip(p.url)} />
                <span className="min-w-0 flex-1">
                  <a className="block truncate font-medium hover:underline" href={p.url} target="_blank" rel="noreferrer noopener" title={p.title || p.url} onClick={(e) => e.stopPropagation()}>{p.title || p.url.replace(/^https?:\/\//, '')}</a>
                  <span className="block break-words text-[12.5px] text-muted-foreground">{p.domain} · Added by you{p.note && <> · {p.note}</>}</span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-2.5 flex items-start gap-2">
        <textarea rows={2} aria-label="Page addresses" aria-describedby={`${id}-hint`} value={text} disabled={busy} onChange={(e) => { setText(e.target.value); setSaid(null) }}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); add() } }}
          placeholder="https://example.com/guide" className="min-w-0 flex-1 resize-y rounded-lg border bg-transparent px-3 py-1.5 outline-none placeholder:text-muted-foreground focus-visible:border-(--brand)" />
        <button type="button" className="btn flex-none" disabled={busy || !text.trim()} onClick={add}>Add</button>
      </div>
      <p role="status" className={`break-words text-[12.5px] ${said ? 'mt-1.5' : ''} ${said?.wrong ? 'text-over' : 'text-muted-foreground'}`}>{said?.text}</p>
    </section>
  )
}
