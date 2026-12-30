import { useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode, type Ref } from 'react'
import type { Brief } from '@openoptimize/scorer'
import type { Editor, JSONContent } from '@tiptap/react'
import { ArrowLeft, ChevronDown, ChevronRight, Cloud, Copy, FileText, Flag, Globe, RotateCcw, Send, Tag, X, type LucideIcon } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { changesOf, showChanges, summaryOf, textRuns } from '@/lib/changes'
import { byDay, changedParts, differences, labelText, nameOf, personOf, sameText, scoreText, timeOf, whenOf, type Difference, type Held } from '@/lib/history'
import type { ImageAddresses } from '@/lib/image-address'
import { propertiesOf } from '@/lib/properties'
import type { Restored, RestorePart, SavedBy, VersionFull, VersionLabel, VersionList, VersionRow } from '@/lib/types'
import { useScore } from '@/score/useScore'
import { Draft, readDoc, useReader } from './Editor'
import { MetaFields } from './MetaFields'
import { Button } from './ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from './ui/dialog'
import { Input } from './ui/input'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'

/** Where a brief's earlier versions come from. Set only for people who can change the brief. */
export type HistorySource = {
  list: (only: 'all' | 'key', before?: string) => Promise<VersionList>
  read: (id: string) => Promise<VersionFull>
  /** Keeps the draft at this revision as a version with this name. */
  nameDraft: (name: string, revision: number) => Promise<VersionRow>
  /** Names a version, or takes its name away when blank. */
  name: (id: string, name: string) => Promise<VersionRow>
  restore: (id: string, parts: RestorePart[], revision: number) => Promise<Restored>
  /** The draft as the server has it now. */
  current: () => Promise<Held>
}

const FAILED = 'History could not be loaded. Try again.'
const said = (e: unknown, otherwise: string) => (e instanceof ApiError && e.message ? e.message : otherwise)

/** The list and the version open from it. `settle` saves the draft and gives its revision, or null when it could not. */
export function useHistory(source: HistorySource | undefined, settle: () => Promise<number | null>) {
  const [open, setOpen] = useState(false)
  const [only, setOnly] = useState<'all' | 'key'>('all')
  // Read once a wait is over: the other may have been chosen meanwhile.
  const wanted = useRef(only)
  const [list, setList] = useState<VersionList | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [picked, setPicked] = useState<VersionRow | null>(null)
  const [full, setFull] = useState<VersionFull | null>(null)
  const [readError, setReadError] = useState('')
  // The latest thing asked for of each kind: an answer to an earlier one is not shown.
  const asked = useRef(0)
  const reading = useRef(0)

  const load = async (which: 'all' | 'key', before?: string) => {
    if (!source) return
    const n = ++asked.current
    setBusy(true)
    setError('')
    try {
      const got = await source.list(which, before)
      if (n === asked.current) setList((had) => (before && had ? { ...got, versions: [...had.versions, ...got.versions] } : got))
    } catch (e) {
      if (n === asked.current) setError(said(e, FAILED))
    } finally {
      if (n === asked.current) setBusy(false)
    }
  }
  const start = async () => {
    setOpen(true)
    // What is typed is saved first, so the list starts from the draft on the screen.
    await settle()
    await load(wanted.current)
  }
  const pick = async (version: VersionRow) => {
    if (!source) return
    const n = ++reading.current
    setComparing(false)
    setPicked(version)
    setFull((had) => (had?.id === version.id ? had : null))
    setReadError('')
    try {
      const got = await source.read(version.id)
      if (n === reading.current) setFull(got)
    } catch (e) {
      if (n === reading.current) setReadError(said(e, 'That version could not be loaded. Try again.'))
    }
  }
  // Opened to see what differs from the draft, rather than to read.
  const [comparing, setComparing] = useState(false)
  /** Opens the list at one version, known only by its id, on what differs from the draft now. */
  const openAt = async (id: string) => {
    if (!source) return
    const n = ++reading.current
    setOpen(true)
    void load(wanted.current)
    try {
      const got = await source.read(id)
      if (n === reading.current) { setComparing(true); setPicked(got); setFull(got) }
    } catch (e) {
      if (n === reading.current) setError(said(e, FAILED))
    }
  }
  const leave = () => {
    reading.current++
    setPicked(null)
    setFull(null)
    setReadError('')
  }
  const close = () => { leave(); setOpen(false) }
  /** Names the version open, or else the draft as it is now. Gives back what went wrong. */
  const rename = async (name: string): Promise<string | null> => {
    if (!source) return null
    try {
      if (picked) {
        const next = await source.name(picked.id, name)
        // Another may have been opened, or this one closed, since.
        setPicked((now) => (now?.id === next.id ? next : now))
        setFull((had) => (had?.id === next.id ? { ...had, labels: next.labels } : had))
      } else {
        const revision = await settle()
        if (revision === null) return 'Your changes are not saved yet, so this was not named. Try again once they are.'
        await source.nameDraft(name, revision)
      }
      await load(wanted.current)
      return null
    } catch (e) {
      return said(e, 'That name was not saved. Try again.')
    }
  }
  return {
    source, open, start, openAt, close, only, choose: (which: 'all' | 'key') => { wanted.current = which; setOnly(which); void load(which) },
    list, error, busy, again: () => void load(only), more: () => void load(only, list?.versions.at(-1)?.id),
    picked, full, readError, comparing, pick, leave, rename,
  }
}

export type HistoryState = ReturnType<typeof useHistory>

const ICONS: Record<VersionLabel['what'], LucideIcon> = { named: Tag, imported: Globe, done: Flag, before_docs: FileText, before_api: Cloud, before_restore: RotateCcw, unsaved: Copy, sent: Send }

/** Names the version that is open, or else the draft as it is now. */
export function NameVersion({ state }: { state: HistoryState }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const id = useId()
  const had = state.picked ? nameOf(state.picked) : ''
  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    const wrong = await state.rename(name.trim())
    setBusy(false)
    setProblem(wrong)
    if (!wrong) setOpen(false)
  }
  return (
    <Popover open={open} onOpenChange={(next) => { setOpen(next); if (next) { setName(had); setProblem(null) } }}>
      <PopoverTrigger render={<button type="button" className="btn flex-none" />}>{had ? 'Rename' : 'Name this version'}</PopoverTrigger>
      <PopoverContent align="end">
        <form onSubmit={save} className="grid gap-2">
          <label htmlFor={id} className="font-medium">{state.picked ? 'Name for this version' : 'Name for the draft as it is now'}</label>
          <Input id={id} value={name} maxLength={80} required={!had} placeholder="Ready for review" disabled={busy} onChange={(e) => setName(e.target.value)} />
          {had && <p className="text-[12.5px] text-muted-foreground">Leave it blank to take the name away.</p>}
          {problem && <p className="text-[12.5px] text-over" role="alert">{problem}</p>}
          <Button type="submit" disabled={busy} className="justify-self-end">{busy ? 'Saving…' : 'Save name'}</Button>
        </form>
      </PopoverContent>
    </Popover>
  )
}

function Line({ version, open, onPick, inner = false }: { version: VersionRow; open: boolean; onPick: () => void; inner?: boolean }) {
  const person = personOf(version)
  return (
    <button type="button" aria-current={open || undefined} onClick={onPick} className={`grid w-full grid-cols-[1fr_auto] gap-x-3 rounded-[10px] px-2.5 py-2 text-left hover:bg-accent aria-[current]:bg-accent ${inner ? 'pl-5' : ''}`}>
      <span className="font-semibold">{timeOf(version.at)}</span>
      <span className="font-mono text-[13.5px] font-semibold tabular-nums">{version.score !== null && <><span className="sr-only">Score </span>{version.score}</>}</span>
      {version.labels.map((label) => {
        const Icon = ICONS[label.what]
        return <span key={`${label.what} ${label.by}`} className="col-span-2 flex min-w-0 items-start gap-1.5 text-[13px]"><Icon aria-hidden className="mt-[3px] size-3.5 flex-none text-muted-foreground" /><span className="min-w-0 break-words">{labelText(label)}</span></span>
      })}
      <span className="col-span-2 min-w-0 break-words text-[12.5px] text-muted-foreground">{person && `${person} · `}{version.words.toLocaleString('en-AU')} words</span>
    </button>
  )
}

/** The versions by day, newest first, in the side panel's place. */
export function HistoryPanel({ state, now, narrow, onClose }: { state: HistoryState; now: Pick<SavedBy, 'score' | 'words'>; narrow: boolean; onClose: () => void }) {
  const { list, picked } = state
  const [unfolded, setUnfolded] = useState<ReadonlySet<string>>(new Set())
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => { closer.current?.focus() }, [])
  const days = useMemo(() => byDay(list?.versions ?? []), [list])
  const flip = (id: string) => setUnfolded((had) => {
    const next = new Set(had)
    if (!next.delete(id)) next.add(id)
    return next
  })
  const current = list && (
    <li>
      <button type="button" aria-current={!picked || undefined} onClick={() => (narrow ? onClose() : state.leave())} className="grid w-full grid-cols-[1fr_auto] gap-x-3 rounded-[10px] px-2.5 py-2 text-left hover:bg-accent aria-[current]:bg-accent">
        <span className="font-semibold">Current draft</span>
        <span className="font-mono text-[13.5px] font-semibold tabular-nums">{now.score !== null && <><span className="sr-only">Score </span>{now.score}</>}</span>
        <span className="col-span-2 min-w-0 break-words text-[12.5px] text-muted-foreground">{[personOf(list.now), `saved ${whenOf(list.now.at)}`].filter(Boolean).join(', ').replace(/^s/, 'S')}</span>
      </button>
    </li>
  )
  return (
    <>
      <div className="flex h-12 flex-none items-center gap-1 px-1">
        <h2 className="pl-1.5 font-semibold">History</h2>
        <button ref={closer} type="button" className="btn ml-auto" onClick={onClose}><X className="size-3.5" aria-hidden />Close</button>
      </div>
      <div className="card flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="flex flex-none flex-wrap items-center justify-between gap-2 border-b px-3 py-2.5">
          <div role="group" aria-label="Which versions to show" className="flex rounded-[10px] bg-muted p-0.5">
            {(['all', 'key'] as const).map((which) => (
              <button key={which} type="button" aria-pressed={state.only === which} onClick={() => state.choose(which)} className="h-7 rounded-lg px-3 text-[13.5px] font-semibold text-muted-foreground aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-sm">{which === 'all' ? 'All' : 'Key moments'}</button>
            ))}
          </div>
          <NameVersion state={state} />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2" aria-busy={state.busy}>
          {list?.filled_by != null && (
            <p role="status" className="mx-1 mb-2 rounded-[10px] bg-(--low-bg) px-3 py-2 text-[12.5px]">
              Share links have used up their room in this brief’s history, so fewer of their own changes are kept. Your team’s changes are all still kept. {list.filled_by ? `Most came through “${list.filled_by}”. ` : ''}If you don’t expect that, end the link in Share.
            </p>
          )}
          {state.error && <p role="alert" className="px-2.5 py-2 text-over">{state.error} <button type="button" className="font-semibold underline" onClick={state.again}>Try again</button></p>}
          {!list && !state.error && <p role="status" className="px-2.5 py-2 text-muted-foreground">Loading…</p>}
          {list && <ul aria-label="Now">{current}</ul>}
          {days.map(({ day, rows }) => (
            <section key={day} aria-label={day}>
              <h3 className="px-2.5 pb-1 pt-3 text-[12.5px] font-semibold text-muted-foreground">{day}</h3>
              <ul className="grid gap-0.5">
                {rows.map(({ version, folded }) => {
                  const shown = unfolded.has(version.id)
                  return (
                    <li key={version.id}>
                      <Line version={version} open={picked?.id === version.id} onPick={() => void state.pick(version)} />
                      {folded.length > 0 && (
                        <button type="button" aria-expanded={shown} onClick={() => flip(version.id)} className="ml-1.5 flex items-center gap-1 rounded-lg px-1.5 py-1 text-[12.5px] font-semibold text-muted-foreground hover:bg-accent hover:text-foreground">
                          {shown ? <ChevronDown className="size-3.5" aria-hidden /> : <ChevronRight className="size-3.5" aria-hidden />}
                          {folded.length} more just before
                        </button>
                      )}
                      {shown && <ul>{folded.map((v) => <li key={v.id}><Line inner version={v} open={picked?.id === v.id} onPick={() => void state.pick(v)} /></li>)}</ul>}
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
          {list && !list.versions.length && (
            <p className="px-2.5 py-3 text-muted-foreground">
              {state.only === 'key' ? 'No key moments yet. A version you name, an import and a draft marked done show here.' : 'No earlier versions yet. They are kept by themselves as the draft changes.'}
            </p>
          )}
          {list?.more && <button type="button" className="btn mx-2.5 my-3" disabled={state.busy} onClick={state.more}>{state.busy ? 'Loading…' : 'Show older versions'}</button>}
        </div>
      </div>
    </>
  )
}

const nothing = () => {}

/** An earlier version on the page, in the draft's place. It can be read and copied, never typed in. */
export function VersionPage({ state, brief, keyword, addresses, draftNow, cannot, wrong, takesFocus, onBack, onRestore }: {
  state: HistoryState
  brief: Brief
  keyword: string
  addresses?: ImageAddresses
  /** The draft as it is now, to compare with. */
  draftNow: () => Promise<Held>
  /** Why nothing can be restored until the page is reloaded. */
  cannot: string
  /** Why the last try didn't work. It can be tried again. */
  wrong: string
  /** The list is out of the way, so this has its Name button and the focus. */
  takesFocus: boolean
  onBack: () => void
  onRestore: (version: VersionFull, reader: Editor) => void
}) {
  const { picked, full } = state
  const [reader, setReader] = useState<Editor | null>(null)
  const [view, setView] = useState<'text' | 'in' | 'since'>('text')
  // Each version opens on its own text.
  useEffect(() => { setView(state.comparing ? 'since' : 'text') }, [picked?.id, state.comparing])
  const back = useRef<HTMLButtonElement>(null)
  // Where the list has made way for this, focus comes along. Beside the list it stays there, to go down it.
  useEffect(() => { if (takesFocus) back.current?.focus() }, [takesFocus])
  if (!picked) return null
  const ready = full && reader && !reader.isDestroyed ? { full, reader } : null
  return (
    <div className="card page flex min-w-0 flex-1 flex-col overflow-hidden" data-testid="version-page">
      {/* One header throughout, so focus on it is not lost when the version arrives. */}
      <Head picked={picked} back={back} onBack={onBack} name={takesFocus && <NameVersion state={state} />} cannot={cannot} wrong={wrong} restore={ready ? () => onRestore(ready.full, ready.reader) : undefined} />
      {full && (
        <div className="flex-none border-b px-3 py-1.5">
          <div className="seg" role="group" aria-label="What to show">
            {VIEWS.filter(([id]) => id !== 'in' || !isUnsaved(full)).map(([id, label]) => (
              <button key={id} type="button" aria-pressed={view === id} onClick={() => setView(id)}>{id === 'since' && isUnsaved(full) ? 'What differs' : label}</button>
            ))}
          </div>
        </div>
      )}
      {/* The version stays loaded behind its changes: a restore reads from it. */}
      {full && view !== 'text' && <Changes key={`${full.id} ${view}`} full={full} view={view} source={state.source!} draftNow={draftNow} addresses={addresses} />}
      {full
        ? <Loaded key={full.id} hidden={view !== 'text'} full={full} brief={brief} keyword={keyword} addresses={addresses} onReader={setReader} />
        : (
          <p className="p-8 text-muted-foreground" role={state.readError ? 'alert' : 'status'}>
            {state.readError || 'Loading…'} {state.readError && <button type="button" className="font-semibold underline" onClick={() => void state.pick(picked)}>Try again</button>}
          </p>
        )}
    </div>
  )
}

const VIEWS = [['text', 'Version'], ['in', 'What it changed'], ['since', 'Changed since']] as const
const isUnsaved = (version: VersionRow) => version.labels.some((label) => label.what === 'unsaved')

/** Two drafts side by side as one: the newer, with what was taken out of the older put back in, struck through. */
function Changes({ full, view, source, draftNow, addresses }: { full: VersionFull; view: 'in' | 'since'; source: HistorySource; draftNow: () => Promise<Held>; addresses?: ImageAddresses }) {
  const [pair, setPair] = useState<{ before: Held; after: Held } | 'first' | null>(null)
  const [error, setError] = useState('')
  const [tries, setTries] = useState(0)
  const asks = useRef({ source, draftNow })
  asks.current = { source, draftNow }
  useEffect(() => {
    let gone = false
    setError('')
    void (async () => {
      const { source, draftNow } = asks.current
      const mine = heldOf(full, full.doc)
      try {
        let got: { before: Held; after: Held } | 'first' = 'first'
        if (view === 'since') {
          const now = await draftNow()
          // An unsaved copy was written over the draft and never became it, so it is the newer of the two.
          got = isUnsaved(full) ? { before: now, after: mine } : { before: mine, after: now }
        } else {
          for (let from = full.id, more = true; more && got === 'first';) {
            const page = await source.list('all', from)
            const earlier = page.versions.find((version) => !isUnsaved(version))
            if (earlier) {
              const was = await source.read(earlier.id)
              got = { before: heldOf(was, was.doc), after: mine }
            }
            more = page.more
            from = page.versions.at(-1)?.id ?? from
          }
        }
        if (!gone) setPair(got)
      } catch (e) {
        if (!gone) setError(said(e, 'What changed could not be worked out. Try again.'))
      }
    })()
    return () => { gone = true }
  }, [full, view, tries])
  if (error) return <p className="p-8 text-muted-foreground" role="alert">{error} <button type="button" className="font-semibold underline" onClick={() => setTries(tries + 1)}>Try again</button></p>
  if (!pair) return <p className="p-8 text-muted-foreground" role="status">Loading…</p>
  if (pair === 'first') return <p className="p-8 text-muted-foreground" role="status">This is the earliest version kept, so there is nothing to compare it with.</p>
  return <Compared before={pair.before} after={pair.after} addresses={addresses} />
}

function Compared({ before, after, addresses }: { before: Held; after: Held; addresses?: ImageAddresses }) {
  const reader = useReader({ doc: after.doc, addresses, label: 'What changed in the draft' })
  const [summary, setSummary] = useState('')
  const [count, setCount] = useState(0)
  const page = useRef<HTMLDivElement>(null)
  const at = useRef(-1)
  useEffect(() => {
    if (!reader || reader.isDestroyed) return
    const changes = changesOf(readDoc(before.doc, reader.schema), reader.state.doc)
    const shown = showChanges(changes)
    reader.registerPlugin(shown)
    setSummary(summaryOf(changes, reader.state.doc))
    setCount(changes.length)
    return () => { if (!reader.isDestroyed) reader.unregisterPlugin(shown.spec.key!) }
  }, [reader, before.doc])
  const step = () => {
    const marks = page.current?.querySelectorAll<HTMLElement>('[data-change]')
    if (!marks?.length) return
    at.current = (at.current + 1) % marks.length
    marks[at.current]!.scrollIntoView({ block: 'center' })
  }
  const parts = changedParts(before, after)
  return (
    <>
      <div className="flex flex-none items-center gap-3 bg-muted px-4 py-1.5 text-[13px]">
        <p className="min-w-0 flex-1" role="status" data-testid="changes-summary">{summary}</p>
        {count > 1 && <button type="button" className="btn flex-none bg-(--page-bg)" onClick={step}>Next change</button>}
      </div>
      <div ref={page} className="min-h-0 flex-1 overflow-y-auto px-10 pt-8 max-md:px-5 max-md:pt-6">
        {parts.length > 0 && (
          <dl className="mb-8 grid gap-2.5 border-b pb-6 text-[13.5px]" data-testid="changed-parts">
            {parts.map(({ label, was, is }) => (
              <div key={label} className="grid gap-0.5">
                <dt className="font-medium text-muted-foreground">{label}</dt>
                <dd className="min-w-0 break-words" data-change>
                  {textRuns(was, is).map(({ kind, text }, i) => (kind === 'same' ? <span key={i}>{text}</span> : kind === 'added' ? <ins key={i} className="change-added">{text}</ins> : <del key={i} className="change-removed">{text}</del>))}
                </dd>
              </div>
            ))}
          </dl>
        )}
        <Draft editor={reader} />
      </div>
    </>
  )
}

function Head({ picked, back, onBack, name, cannot, wrong, restore }: { picked: VersionRow; back: Ref<HTMLButtonElement>; onBack: () => void; name: ReactNode; cannot: string; wrong: string; restore?: () => void }) {
  const about = [...picked.labels.map(labelText), personOf(picked), `${picked.words.toLocaleString('en-AU')} words`].filter(Boolean).join(' · ')
  return (
    <div className="flex min-h-12 flex-none flex-wrap items-center gap-x-2 gap-y-1.5 border-b px-3 py-1.5">
      <button ref={back} type="button" aria-label="Back" title="Back" className="tool flex-none" onClick={onBack}><ArrowLeft className="size-4" /></button>
      <div className="min-w-0 flex-1 basis-40">
        <h2 className="truncate font-semibold">{whenOf(picked.at)}</h2>
        <p className="truncate text-[12.5px] text-muted-foreground" title={about}>{about}</p>
      </div>
      <div className="ml-auto flex flex-none gap-2">
        {name}
        <Button type="button" disabled={!restore || Boolean(cannot)} title={cannot || undefined} onClick={restore}>Restore…</Button>
      </div>
      {(cannot || wrong) && <p className="basis-full text-[12.5px] text-muted-foreground" role="status">{cannot || wrong}</p>}
    </div>
  )
}

function Loaded({ hidden, full, brief, keyword, addresses, onReader }: { hidden: boolean; full: VersionFull; brief: Brief; keyword: string; addresses?: ImageAddresses; onReader: (reader: Editor | null) => void }) {
  const reader = useReader({ doc: full.doc, addresses, label: `The draft from ${whenOf(full.at)}` })
  useEffect(() => {
    onReader(reader)
    return () => onReader(null)
  }, [reader, onReader])
  const meta = useMemo(() => ({ title: full.seo_title, description: full.description }), [full.seo_title, full.description])
  const scored = useScore(brief, full.doc, meta)
  return (
    <div className={hidden ? 'hidden' : 'flex min-h-0 flex-1 flex-col'}>
      <p className="flex-none bg-muted px-4 py-2 text-[13px]" role="status" data-testid="version-score">{scoreText(full.score, scored?.result.score ?? null, full.brief_changed)}</p>
      <div className="min-h-0 flex-1 overflow-y-auto px-10 pt-12 max-md:px-5 max-md:pt-8">
        <MetaFields brief={brief} meta={meta} editable={false} onChange={nothing} slug={full.slug} keyword={keyword} />
        <Draft editor={reader} />
      </div>
    </div>
  )
}

/** A version as the restore compares it. `doc` is the reader's own, so both sides are written the same way. */
export const heldOf = (version: VersionFull, doc: JSONContent): Held => ({
  doc, words: version.words, title: version.seo_title, description: version.description, slug: version.slug,
  props: propertiesOf(version.properties), ticked: version.facts_ticked, missing: version.facts_missing,
})

/** Asks what to put back. `now` is the draft as it was once saved, when this opened. */
export function RestoreDialog({ version, then, now, sent, onRestore, onClose }: {
  version: VersionFull
  then: Held
  now: Held
  /** The draft has been sent to WordPress. */
  sent: boolean
  /** Gives back what went wrong, or null once it is done. */
  onRestore: (parts: RestorePart[]) => Promise<string | null>
  onClose: () => void
}) {
  const [{ differ, same }] = useState(() => differences(then, now, sent))
  const [on, setOn] = useState<ReadonlySet<RestorePart>>(() => new Set(differ.filter((d) => d.on).map((d) => d.part)))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const flip = (part: RestorePart) => setOn((had) => {
    const next = new Set(had)
    if (!next.delete(part)) next.add(part)
    return next
  })
  const go = async () => {
    setBusy(true)
    setProblem(await onRestore(differ.filter((d) => on.has(d.part)).map((d) => d.part)))
    setBusy(false)
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Restore the version from {whenOf(version.at).replace(/^(Today|Yesterday)/, (d) => d.toLowerCase())}?</DialogTitle>
          <DialogDescription>{differ.length ? 'Your current draft is kept in History first, so you can go back to it.' : 'This version is the same as your draft, so there is nothing to put back.'}</DialogDescription>
        </DialogHeader>
        {differ.length > 0 && <ul className="grid divide-y">{differ.map((d) => <Choice key={d.part} d={d} on={on.has(d.part)} busy={busy} onFlip={() => flip(d.part)} />)}</ul>}
        {differ.length > 0 && same.length > 0 && <p className="text-[12.5px] text-muted-foreground">{sameText(same)}</p>}
        {problem && <p className="text-over" role="alert">{problem}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>{differ.length ? 'Cancel' : 'Close'}</button>
          {differ.length > 0 && <Button type="button" disabled={busy || !on.size} onClick={() => void go()}>{busy ? 'Restoring…' : 'Restore'}</Button>}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function Choice({ d, on, busy, onFlip }: { d: Difference; on: boolean; busy: boolean; onFlip: () => void }) {
  const id = useId()
  return (
    <li className="flex gap-2.5 py-2.5">
      <input id={id} type="checkbox" className="mt-0.5 size-4 flex-none accent-(--brand)" aria-describedby={`${id}-detail`} checked={on} disabled={busy} onChange={onFlip} />
      <span className="min-w-0">
        <label htmlFor={id} className="font-semibold">{d.label}</label>
        <span id={`${id}-detail`} className="line-clamp-3 break-words text-[12.5px] text-muted-foreground">{d.detail}</span>
      </span>
    </li>
  )
}
