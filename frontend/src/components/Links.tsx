// The Links view in the brief panel: the site's pages this draft could link to, with the words and the
// sentence for each (decision 0123). The scorer picks them; nothing is linked without a press.
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { LinkPlace, LinkSource } from '@openoptimize/scorer'
import { Check, ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react'
import { Link } from 'react-router'
import { again, type LinkKind, type LinkRow, type LinksControl, type LinkSpot, type LinksTab } from '@/lib/links'
import { shortAddress } from '@/lib/sites'
import { Explained } from './Evidence'
import { SiteMark } from './SiteIcon'

const STEP = 20
const SMALL = 'btn h-7! px-2.5! text-[12.5px] pointer-coarse:h-9!'
const PLAIN = 'h-7 rounded-lg px-2 text-[12.5px] font-medium text-muted-foreground first:-ml-2 hover:bg-muted hover:text-foreground pointer-coarse:h-9'
const STEPPER = 'tool size-7! pointer-coarse:size-9!'
const GROUPS: { kind: LinkKind; name: string; about: string }[] = [
  { kind: 'good', name: 'Good matches', about: 'Your draft already uses the page’s own words.' },
  { kind: 'check', name: 'Check the fit', about: 'Your draft uses a term that is also in the page’s title, main heading or target keyword. It may mean something wider than the page, so read the sentence first.' },
  { kind: 'none', name: 'No words yet', about: 'The page is related, but your paragraphs have no words for it yet. Write a line about it to link it.' },
]
const SOURCES: Record<LinkSource, string> = {
  keyword: 'The page’s target keyword', title: 'The page’s title', h1: 'The page’s main heading', h2: 'A subheading on the page', slug: 'The page’s address',
  search: 'A search the page is found for', term: 'A phrase the page uses often', other: 'Another phrase for the page',
}
const count = (n: number) => n.toLocaleString('en-AU')

const Quiet = ({ children }: { children: ReactNode }) => <p className="mt-4 text-muted-foreground">{children}</p>

function Sentence({ spot, onShow }: { spot: LinkSpot | null; onShow: () => void }) {
  if (!spot) return null
  return (
    <button type="button" data-do="sentence" onClick={onShow} title="Show in the draft" className="mt-1 block w-full text-left leading-normal text-muted-foreground hover:text-foreground">
      <span className="line-clamp-3 break-words">{spot.before}<mark className="rounded-xs bg-(--ok-bg) px-0.5 font-medium text-(--ok-fg)">{spot.text}</mark>{spot.after}</span>
    </button>
  )
}

type ItemProps = { row: LinkRow; l: LinksControl; home: string; show: (address: string, place: LinkPlace) => void; look: (place: LinkPlace | null) => void; onAdd: (row: LinkRow, place: LinkPlace) => void; onUndo: (row: LinkRow) => void; onSkip: (row: LinkRow) => void }

function Item({ row, l, home, show, look, onAdd, onUndo, onSkip }: ItemProps) {
  // Which place, once the person has stepped to one. Until then it is the best, even as that moves.
  const [stepped, setStepped] = useState<LinkPlace | null>(null)
  const [why, setWhy] = useState(false)
  const linked = row.state === 'linked'
  const name = row.title || shortAddress(row.address, home)
  const still = stepped && again(row.places, stepped)
  const at = linked ? 0 : still ? row.places.indexOf(still) : row.best
  const place = row.places[at]
  const step = (by: number) => {
    const next = (at + by + row.places.length) % row.places.length
    setStepped(row.places[next]!)
    look(row.places[next]!)
  }
  const words = row.source ? SOURCES[row.source] : `The term “${row.phrase}”`
  return (
    <li data-row={row.address} className="px-3 py-2.5" onMouseEnter={() => place && !linked && look(place)} onMouseLeave={() => look(null)}>
      <button type="button" data-do="title" aria-expanded={why} onClick={() => setWhy(!why)} className="flex w-full items-start gap-2 text-left font-medium hover:underline">
        <span className="min-w-0 flex-1 break-words">{name}</span>
        <ChevronDown className={`mt-0.5 size-4 flex-none text-muted-foreground transition-transform ${why ? 'rotate-180' : ''}`} aria-hidden />
      </button>
      {row.competes && <p className="mt-0.5 text-[12.5px] text-over">Has the same target keyword as this draft, so the two may compete.</p>}
      {why && (
        <dl className="ev-rows mt-1! mb-1 text-[12.5px]">
          <div><dt>Address</dt><dd className="min-w-0"><a className="break-words underline underline-offset-2" href={row.address} target="_blank" rel="noreferrer noopener">{shortAddress(row.address, home)}</a></dd></div>
          <div><dt>Shared terms</dt><dd className="min-w-0 break-words">{row.shared.join(', ')}</dd></div>
          {row.phrase && <div><dt>Words from</dt><dd className="min-w-0 break-words">{words}{row.impressions !== null && `, shown ${count(row.impressions)} ${row.impressions === 1 ? 'time' : 'times'}`}</dd></div>}
        </dl>
      )}
      {place ? <Sentence spot={l.spot(place)} onShow={() => show(row.address, place)} /> : row.phrase && <p className="mt-1 break-words text-muted-foreground">Try writing “{row.phrase}”</p>}
      {(l.canEdit || (!linked && row.places.length > 1)) && (
        <div className="mt-2 flex min-h-7 items-center gap-1.5">
          {linked ? (
            <>
              <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-good"><Check className="size-4" aria-hidden />Linked</span>
              {row.mine && <button key="undo" type="button" data-do="undo" className={`${SMALL} ml-auto`} aria-label={`Undo link: ${name}`} onClick={() => onUndo(row)}>Undo</button>}
            </>
          ) : (
            <>
              {l.canEdit && place && <button key="add" type="button" data-do="add" className={SMALL} aria-label={`Add link: ${name}`} onClick={() => onAdd(row, place)}>Add link</button>}
              {l.canEdit && <button key="skip" type="button" data-do="skip" className={PLAIN} aria-label={`Skip: ${name}`} onClick={() => onSkip(row)}>Skip</button>}
              {row.places.length > 1 && (
                <span className="ml-auto flex items-center text-[12.5px] tabular-nums text-muted-foreground">
                  <button type="button" className={STEPPER} aria-label={`Previous place: ${name}`} title="Previous place" onClick={() => step(-1)}><ChevronLeft className="size-4" /></button>
                  <span role="status">{at + 1} of {row.places.length}</span>
                  <button type="button" className={STEPPER} aria-label={`Next place: ${name}`} title="Next place" onClick={() => step(1)}><ChevronRight className="size-4" /></button>
                </span>
              )}
            </>
          )}
        </div>
      )}
    </li>
  )
}

/** `onShow` is set where the panel covers the draft: it takes the panel away, so the words can be seen. */
export function LinksView({ l, onShow }: { l: LinksControl; onShow?: () => void }) {
  const { view, data } = l
  const [tab, setTab] = useState<LinksTab>(view.current.tab)
  const [shown, setShown] = useState(view.current.shown)
  view.current.tab = tab
  view.current.shown = shown
  const list = useRef<HTMLDivElement>(null)
  const [said, setSaid] = useState('')

  const latest = useRef(l)
  latest.current = l
  const covers = useRef(Boolean(onShow))
  covers.current = Boolean(onShow)
  useEffect(() => {
    // Pages may have been read, or the brief changed, since this screen opened.
    latest.current.reload()
    latest.current.show(null)
    // Back from looking at some words on a phone: at the row they were in.
    const from = view.current.from
    view.current.from = null
    if (from) {
      const row = list.current?.querySelector<HTMLElement>(`[data-row="${CSS.escape(from)}"]`)
      row?.scrollIntoView({ block: 'center' })
      // Once the panel has put the focus where it does on opening.
      requestAnimationFrame(() => row?.querySelector<HTMLElement>('[data-do="sentence"]')?.focus({ preventScroll: true }))
    }
    return () => { if (!covers.current) latest.current.show(null) }
  }, [view])

  // The button just pressed goes with its row, or gives way to another: focus moves to what took its place.
  const next = useRef<{ address: string | null; does: string } | null>(null)
  useLayoutEffect(() => {
    const active = document.activeElement
    if (!next.current || (active && active !== document.body && active.isConnected)) return
    const { address, does } = next.current
    next.current = null
    const row = address === null ? null : list.current?.querySelector(`[data-row="${CSS.escape(address)}"]`)
    const to = row?.querySelector<HTMLElement>(`[data-do="${does}"]`) ?? row?.querySelector<HTMLElement>('button') ?? list.current?.querySelector<HTMLElement>('.seg [aria-pressed="true"]')
    to?.focus({ preventScroll: Boolean(row) })
  })
  /** The row after this one on screen, or the one before the last. */
  const neighbour = (address: string): string | null => {
    const rows = [...(list.current?.querySelectorAll<HTMLElement>('[data-row]') ?? [])].map((r) => r.dataset.row!)
    const at = rows.indexOf(address)
    return rows[at + 1] ?? rows[at - 1] ?? null
  }

  // Words chosen stay marked when the pointer leaves their row, until another row is looked at.
  const chosen = useRef(false)
  const look = (place: LinkPlace | null) => {
    if (!place && chosen.current) return
    chosen.current = false
    l.show(place)
  }
  const show = (address: string, place: LinkPlace) => {
    chosen.current = true
    if (!onShow) return l.show(place, true)
    view.current.from = address
    onShow()
    // Once the panel is off the draft.
    requestAnimationFrame(() => l.show(place, true))
  }
  const onAdd = (row: LinkRow, place: LinkPlace) => {
    next.current = { address: row.address, does: 'undo' }
    setSaid(l.add(row, place) ? `Linked “${place.text}” to ${row.title || row.address}.` : 'Those words have changed, so nothing was linked.')
  }
  const onUndo = (row: LinkRow) => {
    next.current = { address: row.address, does: 'add' }
    setSaid(l.undo(row) ? `Link to ${row.title || row.address} taken out.` : 'That link has changed, so nothing was taken out.')
  }
  const onSkip = (row: LinkRow) => {
    next.current = { address: neighbour(row.address), does: 'title' }
    l.show(null)
    l.skip(row.address, true)
    setSaid(`Skipped ${row.title || row.address}.`)
  }
  // Undo works from here too: after a press, the draft does not have the focus.
  const onKeyDown = (e: KeyboardEvent) => {
    // Focus moves from Add link to Undo and back, so a key held down would do both over and over.
    if (e.repeat && (e.key === 'Enter' || e.key === ' ')) return e.preventDefault()
    const key = e.key.toLowerCase()
    if (!(e.metaKey || e.ctrlKey) || e.altKey || (key !== 'z' && key !== 'y') || (key === 'y' && e.metaKey) || !l.canEdit) return
    e.preventDefault()
    const back = key === 'z' && !e.shiftKey
    const active = document.activeElement
    const address = active?.closest<HTMLElement>('[data-row]')?.dataset.row
    if (address) next.current = { address, does: back ? 'add' : 'undo' }
    const done = l.history(back)
    setSaid(done ? (back ? 'Undone.' : 'Redone.') : back ? 'Nothing to undo.' : 'Nothing to redo.')
  }

  if (!data) {
    return <><p className="text-over" role="alert">{l.failed}</p><button type="button" className="btn mt-3" onClick={l.reload}>Try again</button></>
  }
  const home = data.site?.home ?? ''
  // The server knows it by other spellings too, some with no "https://".
  const own = data.own.find((a) => /^https?:/i.test(a))
  const site = data.site && (
    <div className="flex items-center gap-2.5">
      <SiteMark site={{ name: data.site.name, home }} />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{data.site.name}</span>
        <span className="block text-[12.5px] text-muted-foreground">{data.read ? `${count(data.read)} ${data.read === 1 ? 'page' : 'pages'} read` : 'Pages not read yet'}</span>
      </span>
    </div>
  )
  if (data.state !== 'ready') {
    return (
      <>
        {site}
        <Quiet>{l.pagesAt ? <>Links come from the site’s own pages, once they are read. <Link className="font-medium text-foreground underline underline-offset-2" to={l.pagesAt}>Read them on the Pages screen</Link>.</> : 'Links come from the site’s own pages. Ask an owner or admin to read them.'}</Quiet>
      </>
    )
  }

  const open = l.rows.filter((r) => r.state === 'open')
  const skipped = l.rows.filter((r) => r.state === 'skipped')
  // A row stays where it was once its link is added, so the list does not move under the pointer.
  const inGroup = (kind: LinkKind) => l.rows.filter((r) => (r.state === 'linked' ? l.added[r.address] === kind : r.state === 'open' && r.kind === kind))
  const groups = GROUPS.map((g) => ({ ...g, rows: inGroup(g.kind) })).filter((g) => g.rows.length > 0)
  return (
    <div ref={list} onKeyDown={onKeyDown}>
      <span className="sr-only" role="status">{said}</span>
      {site}
      {own && <p className="mt-3 break-words text-[12.5px] text-muted-foreground">This draft is for <a className="text-foreground underline underline-offset-2" href={own} target="_blank" rel="noreferrer noopener">{shortAddress(own, home)}</a></p>}
      {l.error && <p className="mt-3 text-[12.5px] text-over" role="alert">{l.error}</p>}
      <div className="seg mt-4" role="group" aria-label="Which links">
        {([['suggested', 'Suggested', open.length], ['draft', 'In draft', l.inDraft.length], ['skipped', 'Skipped', skipped.length]] as const).map(([key, name, n]) => (
          <button key={key} type="button" aria-pressed={tab === key} className="pointer-coarse:h-9!" onClick={() => { chosen.current = false; l.show(null); setTab(key) }}>{name} <span className="font-normal tabular-nums opacity-70">{count(n)}</span></button>
        ))}
      </div>

      {tab === 'suggested' && (
        <>
          {groups.map(({ kind, name, about, rows }) => (
            <section key={kind} className="mt-4" aria-label={name}>
              <h3 className="flex items-center justify-between text-[12.5px] font-medium"><Explained label={name}>{about}</Explained><span className="font-normal tabular-nums text-muted-foreground">{count(rows.length)}</span></h3>
              <ul className="box mt-1.5 divide-y">
                {rows.slice(0, shown[kind]).map((r) => <Item key={r.address} row={r} l={l} home={home} show={show} look={look} onAdd={onAdd} onUndo={onUndo} onSkip={onSkip} />)}
              </ul>
              {rows.length > shown[kind] && <button type="button" className="btn mt-2 w-full justify-center" aria-label={`Show more: ${name}`} onClick={() => setShown({ ...shown, [kind]: shown[kind] + STEP })}>Show {Math.min(STEP, rows.length - shown[kind])} more</button>}
            </section>
          ))}
          {groups.length === 0 && <Quiet>{data.related === 0 ? 'No page read on this site shares this brief’s terms.' : 'No more pages to link to.'}</Quiet>}
          {data.related > data.targets.length && <Quiet>These are the {count(data.targets.length)} most related of {count(data.related)} pages.</Quiet>}
        </>
      )}
      {tab === 'draft' && (l.inDraft.length === 0 ? <Quiet>No links to this site yet.</Quiet> : (
        <ul className="box mt-4 divide-y">
          {l.inDraft.map((d, i) => (
            <li key={`${d.address} ${i}`} data-row={`${i} ${d.address}`} className="flex items-start gap-3 px-3 py-2.5">
              <span className="min-w-0 flex-1">
                <span className="block break-words font-medium">{d.title ?? shortAddress(d.address, home)}</span>
                <Sentence spot={l.spot(d.place)} onShow={() => show(`${i} ${d.address}`, d.place)} />
              </span>
              {l.canEdit && (
                <button
                  type="button" className={`${SMALL} flex-none`} aria-label={`Remove link: ${d.title ?? shortAddress(d.address, home)}`}
                  onClick={() => { next.current = { address: null, does: '' }; l.remove(d); setSaid('Link taken out.') }}
                >Remove</button>
              )}
            </li>
          ))}
        </ul>
      ))}
      {tab === 'skipped' && (skipped.length === 0 ? <Quiet>Nothing skipped.</Quiet> : (
        <ul className="box mt-4 divide-y">
          {skipped.map((r) => (
            <li key={r.address} data-row={r.address} className="flex items-center gap-3 px-3 py-2.5">
              <span className="min-w-0 flex-1 break-words font-medium">{r.title || shortAddress(r.address, home)}</span>
              {l.canEdit && <button type="button" className={`${SMALL} flex-none`} aria-label={`Bring back: ${r.title || shortAddress(r.address, home)}`} onClick={() => { next.current = { address: neighbour(r.address), does: '' }; l.skip(r.address, false); setSaid(`Brought back ${r.title || r.address}.`) }}>Bring back</button>}
            </li>
          ))}
        </ul>
      ))}
    </div>
  )
}
