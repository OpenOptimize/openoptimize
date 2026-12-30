// The Links view in the brief panel: the site's pages this draft could link to, with the words and the
// sentence for each (decision 0123). The scorer picks them; nothing is linked without a press.
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { addressKey, closestPages, sharesWords, wordsToFind, type LinkPlace, type LinkSource } from '@openoptimize/scorer'
import { Check, ChevronDown, ChevronLeft, ChevronRight, Search, X } from 'lucide-react'
import { Link } from 'react-router'
import { useFound, type FoundPage, type LinkKind, type LinkRow, type LinksControl, type LinksData, type LinkSpot, type LinksTab } from '@/lib/links'
import { ApiError } from '@/lib/api'
import { usd } from '@/lib/format'
import { loadSites, shortAddress, useSites } from '@/lib/sites'
import { useReading } from './site/Titles'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { Explained } from './Evidence'
import { SiteMark } from './SiteIcon'

const STEP = 20
const SMALL = 'btn h-7! px-2.5! text-[12.5px] pointer-coarse:h-9!'
const PLAIN = 'h-7 rounded-lg px-2 text-[12.5px] font-medium text-muted-foreground first:-ml-2 hover:bg-muted hover:text-foreground pointer-coarse:h-9'
const STEPPER = 'tool size-7! pointer-coarse:size-9!'
const GROUPS: { kind: LinkKind; name: string; about: string }[] = [
  { kind: 'good', name: 'Good matches', about: 'Your draft already uses the page’s own words.' },
  { kind: 'check', name: 'Check the fit', about: 'Your draft uses a term, or a few words, also in the page’s title, main heading or target keyword. They may mean something wider than the page, so read the sentence first.' },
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

type ItemProps = { row: LinkRow; l: LinksControl; home: string; show: (address: string, place: LinkPlace) => void; look: (place: LinkPlace | null) => void; onStep: (row: LinkRow, by: number) => void; onAdd: (row: LinkRow, place: LinkPlace) => void; onUndo: (row: LinkRow) => void; onSkip: (row: LinkRow) => void; /** Says the draft is for this page. */ onOwn?: (row: LinkRow) => void }

function Item({ row, l, home, show, look, onStep, onAdd, onUndo, onSkip, onOwn }: ItemProps) {
  const [why, setWhy] = useState(false)
  const linked = row.state === 'linked'
  const name = row.title || shortAddress(row.address, home)
  const { at } = row
  const place = row.places[at]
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
      {why && onOwn && <button type="button" className={`${PLAIN} -ml-2 mb-0.5`} aria-label={`This draft is for this page: ${name}`} onClick={() => onOwn(row)}>This draft is for this page</button>}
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
                  <button type="button" className={STEPPER} aria-label={`Previous place: ${name}`} title="Previous place" onClick={() => onStep(row, -1)}><ChevronLeft className="size-4" /></button>
                  <span role="status">{at + 1} of {row.places.length}</span>
                  <button type="button" className={STEPPER} aria-label={`Next place: ${name}`} title="Next place" onClick={() => onStep(row, 1)}><ChevronRight className="size-4" /></button>
                </span>
              )}
            </>
          )}
        </div>
      )}
    </li>
  )
}

const short = (words: string) => (words.length > 80 ? `${words.slice(0, 80).trimEnd()}…` : words)
/** One spelling of an address, so the same page is known however a link to it was written. */
const keyOf = (address: string, home: string) => addressKey(address.startsWith('/') && !address.startsWith('//') && URL.canParse(address, home) ? new URL(address, home).href : address)

/** What scrolls the panel's lists. */
function scrollerOf(at: Element): Element | null {
  for (let el = at.parentElement; el; el = el.parentElement) if (/auto|scroll/.test(getComputedStyle(el).overflowY)) return el
  return null
}

/** Pages to choose from: for the words selected, the closest first, or those that have what was typed. */
function Finder({ l, home, typed, setTyped, onLink, onClear }: { l: LinksControl; home: string; typed: string; setTyped: (typed: string) => void; onLink: (page: FoundPage) => void; onClear: () => void }) {
  const heading = useId()
  const { picked } = l
  const text = picked?.text ?? ''
  const field = useRef<HTMLInputElement>(null)
  const top = useRef<HTMLDivElement>(null)
  const searching = typed.trim() !== ''
  // With nothing typed, the words themselves are looked for too: the best page may share none of the brief's terms.
  const asked = useMemo(() => wordsToFind(text).join(' '), [text])
  const { found, failed } = useFound(l.find, searching ? typed : asked, !searching)
  // Nothing is listed until they are all known, so no page moves under the pointer.
  const waiting = !searching && asked !== '' && !found && !failed
  const near = useMemo(() => {
    if (searching || !text) return found?.pages ?? []
    if (waiting) return []
    const have = new Set(l.rows.map((r) => r.address))
    return closestPages(text, [...l.rows.map(({ address, title }) => ({ address, title })), ...(found?.pages ?? []).filter((p) => !have.has(p.address))]).slice(0, STEP)
  }, [searching, waiting, text, found, l.rows])
  const picking = picked !== null
  // Further down the lists, what took their place would be out of sight. How far down is read before they go, and gone back to after.
  const left = useRef<number | null>(null)
  if (picking && left.current === null && top.current) left.current = scrollerOf(top.current)?.scrollTop ?? null
  useLayoutEffect(() => {
    if (picking) {
      // Pages searched for stay where they are.
      if (!searching) top.current?.scrollIntoView({ block: 'nearest' })
      return
    }
    const scroller = top.current && scrollerOf(top.current)
    if (scroller && left.current !== null) scroller.scrollTop = left.current
    left.current = null
  }, [picking])
  const now = picked && picked.href !== null ? keyOf(picked.href, home) : null
  const replaces = picked?.replaces ?? []
  const pages = `${count(near.length)} ${near.length === 1 ? 'page' : 'pages'}`
  return (
    <>
      <span className="sr-only" role="status">
        {!found ? '' : searching ? (near.length ? `${pages} found.${found.more ? ' There are more.' : ''}` : `No page matches “${typed.trim()}”.`) : picked ? `${pages} to link “${short(text)}” to.` : ''}
      </span>
      <div ref={top} className="scroll-mt-4" />
      {picked && (
        <div className="mt-4 flex min-h-9 items-center gap-2 rounded-[10px] bg-muted py-1 pr-1 pl-3">
          <span id={heading} className="min-w-0 flex-1 break-words">
            Link <b className="font-semibold">“{short(text)}”</b> to
            {replaces.length > 0 && <span className="block truncate text-[12.5px] text-muted-foreground">{picked.href !== null ? `Now ${shortAddress(picked.href, home)}` : replaces.length === 1 ? `Replaces the link to ${shortAddress(replaces[0]!, home)}` : `Replaces ${count(replaces.length)} links`}</span>}
          </span>
          <button type="button" className="tool flex-none pointer-coarse:size-9!" data-clear aria-label="Clear the selected words" title="Clear" onClick={onClear}><X className="size-4" /></button>
        </div>
      )}
      <label className={`box flex h-9 items-center gap-2 px-3 has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-ring ${picked ? 'mt-2' : 'mt-4'}`}>
        <Search className="size-4 flex-none text-muted-foreground" aria-hidden />
        <input ref={field} aria-label="Find a page" placeholder="Find a page" maxLength={300} value={typed} onFocus={l.markPicked} onChange={(e) => setTyped(e.target.value)} className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground" />
        {typed && <button type="button" aria-label="Clear the search" title="Clear" className="text-muted-foreground hover:text-foreground" onClick={() => { setTyped(''); field.current?.focus() }}><X className="size-4" /></button>}
      </label>
      {(picked || searching) && (
        <>
          {near.length > 0 && (
            <ul className="box mt-3 divide-y" aria-labelledby={picked ? heading : undefined} aria-label={picked ? undefined : 'Pages found'}>
              {near.map((p) => (
                <li key={p.address} className="flex items-center gap-3 px-3 py-2.5">
                  <span className="min-w-0 flex-1">
                    <span className="block break-words font-medium">{p.title || shortAddress(p.address, home)}</span>
                    <a className="block truncate text-[12.5px] text-muted-foreground hover:underline" href={p.address} target="_blank" rel="noreferrer noopener">{shortAddress(p.address, home)}</a>
                  </span>
                  {picked && (now !== null && now === keyOf(p.address, home)
                    ? <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-good"><Check className="size-4" aria-hidden />Linked</span>
                    : <button type="button" className={`${SMALL} flex-none`} aria-label={`${replaces.length ? 'Change the link' : 'Link'} to ${p.title || p.address}`} onClick={() => onLink(p)}>{replaces.length ? 'Change' : 'Add link'}</button>)}
                </li>
              ))}
            </ul>
          )}
          {failed && <p className="mt-4 text-over" role="alert">Pages could not be looked up. Try again.</p>}
          {searching && found?.pages.length === 0 && <Quiet>No page matches “{typed.trim()}”.</Quiet>}
          {searching && found?.more && <Quiet>There are more. Type more words to narrow them.</Quiet>}
          {!picked && near.length > 0 && <Quiet>Select words in the draft to link them to one of these.</Quiet>}
          {waiting && <Quiet>Looking for pages…</Quiet>}
          {picked && !searching && !waiting && <Quiet>{near.some((p) => sharesWords(text, p.title)) ? 'Closest pages first. Search to find any other page that has been read.' : `No page’s title has these words.${near.length ? ' These are the pages closest to the brief.' : ''} Search to find any page that has been read.`}</Quiet>}
        </>
      )}
    </>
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
  const [typed, setTyped] = useState('')

  const { choice } = l
  const { sites } = useSites()
  const about = sites?.find((s) => s.id === data?.site?.id)
  const reading = useReading(about, () => void l.reload())
  const [choosing, setChoosing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [refused, setRefused] = useState('')
  // Saved, but the list on screen is from before.
  const [stale, setStale] = useState<LinksData | null>(null)
  const again = async (): Promise<LinksData | null> => {
    const got = await l.reload()
    setStale(got ? null : latest.current.data)
    return got
  }
  const tryAgain = async () => {
    const pressed = document.activeElement
    if (!(await again())) return
    settle({ address: null, does: '' }, pressed)
    setSaid('The list is up to date.')
  }
  /** Saves what the brief is for. True once it is. */
  const say = async (change: Promise<void>): Promise<boolean> => {
    setSaving(true)
    setRefused('')
    setStale(null)
    try {
      await change
      return true
    } catch (e) {
      setRefused(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      return false
    } finally {
      setSaving(false)
    }
  }
  const choose = async (id: string | null, name: string) => {
    setChoosing(false)
    if (!choice || id === (data?.site?.id ?? null)) return
    l.show(null)
    next.current = { address: null, does: 'site' }
    if (await say(choice.choose(id))) setSaid(id ? `This brief is for ${name}.` : 'This brief is for no site.')
  }
  const onOwn = async (row: LinkRow) => {
    if (!choice || saving) return
    const to = neighbour(row.address)
    const pressed = document.activeElement
    l.show(null)
    if ((await say(choice.forPage(row.address))) && (await again())) {
      settle({ address: to, does: 'title' }, pressed)
      setSaid(`This draft is for ${row.title || row.address}. It is no longer suggested.`)
    }
  }
  const clearOwn = async () => {
    if (!choice) return
    const pressed = document.activeElement
    const got = (await say(choice.forPage(null))) && (await again())
    if (got) {
      settle({ address: null, does: '' }, pressed)
      setSaid(got.own.length ? 'Cleared. A page this draft was published to is still left out.' : 'Cleared. The page can be suggested again.')
    }
  }
  const unread = data?.state === 'unread'
  // How many pages there are to read may have changed since the menu asked.
  useEffect(() => { if (unread && data?.site?.id) void loadSites() }, [unread, data?.site?.id])

  const latest = useRef(l)
  latest.current = l
  const covers = useRef(Boolean(onShow))
  covers.current = Boolean(onShow)
  useEffect(() => {
    // Pages may have been read, or the brief changed, since this screen opened.
    void latest.current.reload()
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
  // Once the writer moves focus themselves, a later press must not bring them back. A site's own menu
  // gives focus back as it closes, and what waits for that is done with once the links load.
  useEffect(() => {
    const moved = () => { if (next.current?.does !== 'site') next.current = null }
    document.addEventListener('focusin', moved)
    return () => document.removeEventListener('focusin', moved)
  }, [])
  /** Moves focus after a wait, unless the writer has moved it since they pressed. */
  const settle = (to: { address: string | null; does: string }, pressed: Element | null) => {
    const active = document.activeElement
    if (active === pressed || active === document.body || !active?.isConnected) next.current = to
  }
  useLayoutEffect(() => {
    const active = document.activeElement
    if (!next.current) return
    const elsewhere = Boolean(active && active !== document.body && active.isConnected)
    const { address, does } = next.current
    if (does === 'site') {
      // Once there is something to choose it with again. Done with then even if the writer has gone
      // elsewhere, or a later press would bring them back here.
      const change = saving ? null : list.current?.querySelector<HTMLElement>('[data-site]:not(:disabled)')
      if (!change) return
      next.current = null
      if (!elsewhere) change.focus()
      return
    }
    if (elsewhere) return
    next.current = null
    const row = address === null ? null : list.current?.querySelector(`[data-row="${CSS.escape(address)}"]`)
    const to = row?.querySelector<HTMLElement>(`[data-do="${does}"]`) ?? row?.querySelector<HTMLElement>('button') ?? list.current?.querySelector<HTMLElement>('.seg [aria-pressed="true"]') ?? list.current?.querySelector<HTMLElement>('[data-clear]') ?? list.current?.querySelector<HTMLElement>('input')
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
  const onStep = (row: LinkRow, by: number) => {
    chosen.current = false
    l.step(row, by)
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
  const onLink = (page: FoundPage) => {
    const words = l.picked?.text
    next.current = { address: null, does: '' }
    setTyped('')
    setSaid(l.addPicked(page.address) ? `Linked “${words}” to ${page.title || page.address}.` : 'Those words have changed, so nothing was linked.')
  }
  // Undo works from here too: after a press, the draft does not have the focus.
  const onKeyDown = (e: KeyboardEvent) => {
    // Focus moves from Add link to Undo and back, so a key held down would do both over and over.
    if (e.repeat && (e.key === 'Enter' || e.key === ' ')) return e.preventDefault()
    const key = e.key.toLowerCase()
    // A field undoes its own typing.
    if (e.target instanceof HTMLInputElement) return
    if (!(e.metaKey || e.ctrlKey) || e.altKey || (key !== 'z' && key !== 'y') || (key === 'y' && e.metaKey) || !l.canEdit) return
    e.preventDefault()
    const back = key === 'z' && !e.shiftKey
    const active = document.activeElement
    const address = active?.closest<HTMLElement>('[data-row]')?.dataset.row
    // The words come back selected when their link is undone, and the lists give way.
    next.current = address ? { address, does: back ? 'add' : 'undo' } : { address: null, does: '' }
    const done = l.history(back)
    setSaid(done ? (back ? 'Undone.' : 'Redone.') : back ? 'Nothing to undo.' : 'Nothing to redo.')
  }

  // The same element whatever is shown, so what it says is read out as the rest changes.
  const framed = (children: ReactNode) => <div ref={list} onKeyDown={onKeyDown}><span className="sr-only" role="status">{said}</span>{children}</div>
  if (!data && !l.failed) return framed(<Quiet>Loading…</Quiet>)
  if (!data) {
    return framed(<><p className="text-over" role="alert">{l.failed}</p><button type="button" className="btn mt-3" onClick={() => void l.reload()}>Try again</button></>)
  }
  const home = data.site?.home ?? ''
  // The server knows it by other spellings too, some with no "https://".
  const own = data.page ?? data.own.find((a) => /^https?:/i.test(a))
  const site = data.site && (
    <div className="flex items-center gap-2.5">
      <SiteMark site={{ name: data.site.name, home }} />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{data.site.name}</span>
        <span className="block text-[12.5px] text-muted-foreground">{reading.progress || (data.read ? `${count(data.read)} ${data.read === 1 ? 'page' : 'pages'} read` : 'Pages not read yet')}</span>
      </span>
      {choice && (
        <Popover open={choosing} onOpenChange={setChoosing}>
          <PopoverTrigger render={<button type="button" className={SMALL} disabled={saving} data-site aria-label="Change site" />}>Change</PopoverTrigger>
          <PopoverContent align="end" className="max-h-80 w-60 gap-0.5 overflow-y-auto p-1.5 text-[13.5px]">
            {[...choice.sites, null].map((s) => {
              const on = (s?.id ?? null) === data.site!.id
              return (
                <button key={s?.id ?? ''} type="button" className="nav-item" aria-pressed={on} onClick={() => void choose(s?.id ?? null, s?.name ?? '')}>
                  {s && <SiteMark site={s} />}<span className="truncate">{s?.name ?? 'No site'}</span>{on && <Check className="ml-auto size-4 flex-none" aria-hidden />}
                </button>
              )
            })}
          </PopoverContent>
        </Popover>
      )}
    </div>
  )
  const trouble = refused ? <p className="mt-3 text-[12.5px] text-over" role="alert">{refused}</p>
    : stale && stale === data && <p className="mt-3 text-[12.5px] text-over" role="alert">That was saved, but this list could not be loaded again. <button type="button" className="font-medium underline underline-offset-2" onClick={() => void tryAgain()}>Try again</button></p>
  if (data.state === 'no_site') {
    return framed(
      <>
        <h3 className="font-medium outline-none" data-site tabIndex={-1}>Which site is this for?</h3>
        <p className="mt-0.5 text-muted-foreground">Its pages are offered as links while you write.</p>
        {trouble}
        <ul className="box mt-3 divide-y">
          {choice?.sites.map((s) => (
            <li key={s.id}><button type="button" disabled={saving} className="flex w-full items-center gap-2.5 px-3 py-2.5 text-left font-medium hover:bg-accent" onClick={() => void choose(s.id, s.name)}><SiteMark site={s} /><span className="min-w-0 truncate">{s.name}</span></button></li>
          ))}
        </ul>
      </>
    )
  }
  if (data.state !== 'ready') {
    return framed(
      <>
        {site}
        {trouble}
        {reading.failed && <p className="mt-3 text-[12.5px] text-over" role="alert">{reading.failed}</p>}
        {reading.progress ? <Quiet>Links come from the site’s own pages. They show here once the pages are read.</Quiet>
          : !l.pagesAt ? <Quiet>Links come from the site’s own pages. Ask an owner or admin to read them.</Quiet>
          : about && about.page_count > 0 ? (
            <>
              <Quiet>Links come from the site’s own pages, once they are read. Reading them is usually free{about.read_cost_max > 0 && `, and ${usd(about.read_cost_max)} at most`}.</Quiet>
              <button type="button" className="btn mt-3" disabled={reading.busy} onClick={() => void reading.start()}>{about.page_count === 1 ? 'Read 1 page' : `Read ${count(about.page_count)} pages`}</button>
            </>
          ) : <Quiet>Links come from the site’s own pages, once they are found and read. <Link className="font-medium text-foreground underline underline-offset-2" to={l.pagesAt}>Find them on the Pages screen</Link>.</Quiet>}
      </>
    )
  }

  const open = l.rows.filter((r) => r.state === 'open')
  const skipped = l.rows.filter((r) => r.state === 'skipped')
  // A row stays where it was once its link is added, so the list does not move under the pointer.
  const inGroup = (kind: LinkKind) => l.rows.filter((r) => (r.state === 'linked' ? l.added[r.address] === kind : r.state === 'open' && r.kind === kind))
  const groups = GROUPS.map((g) => ({ ...g, rows: inGroup(g.kind) })).filter((g) => g.rows.length > 0)
  return framed(
    <>
      {site}
      {trouble}
      {own && <p className="mt-3 break-words text-[12.5px] text-muted-foreground">This draft is for <a className="text-foreground underline underline-offset-2" href={own} target="_blank" rel="noreferrer noopener">{shortAddress(own, home)}</a>{choice && data.page && <> · <button type="button" disabled={saving} className="font-medium text-foreground hover:underline" aria-label="Clear the page this draft is for" onClick={() => void clearOwn()}>Clear</button></>}</p>}
      {l.error && <p className="mt-3 text-[12.5px] text-over" role="alert">{l.error}</p>}
      {l.find && <Finder l={l} home={home} typed={typed} setTyped={setTyped} onLink={onLink} onClear={() => { next.current = { address: null, does: '' }; l.unpick() }} />}
      {!(l.find && (l.picked || typed.trim())) && <>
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
                {rows.slice(0, shown[kind]).map((r) => <Item key={r.address} row={r} l={l} home={home} show={show} look={look} onStep={onStep} onAdd={onAdd} onUndo={onUndo} onSkip={onSkip} onOwn={choice && ((r) => void onOwn(r))} />)}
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
      </>}
    </>,
  )
}
