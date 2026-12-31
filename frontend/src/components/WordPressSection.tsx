import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import { X } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { ago as agoFrom } from '@/lib/format'
import { endsAs, siteTime, standing, statusesFor, zoneName } from '@/lib/publish'
import { AS, ASKED, leftOut, onlyLinked, sentAs, STATUS, type SendState } from '@/lib/sending'
import type { ListedPost, SendAttempt, SendChoice, SentPost, SiteTerm } from '@/lib/types'
import { savedSlug } from '@/lib/slug'
import { useLoad } from '@/lib/useLoad'
import { OpenPost, without } from './Send'

const label = 'text-[12.5px] font-semibold text-muted-foreground'
const box = 'w-full rounded-lg bg-transparent px-2.5 py-1.5 text-[14.5px] shadow-[inset_0_0_0_1px_var(--border)] outline-none placeholder:text-muted-foreground focus-visible:shadow-[inset_0_0_0_1.5px_var(--ring)] disabled:opacity-70'
const quiet = 'text-[12.5px] text-muted-foreground'
const said = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')

// In the middle of a sentence.
const ago = (iso: string) => { const text = agoFrom(iso); return text === 'Just now' ? 'just now' : text }

const NEEDS_RECONNECTING = 'This site needs reconnecting before anything can be sent to it. An owner or admin can do that in Settings → Integrations.'

/** Categories or tags, picked from the site's own list. A new one is made in WordPress right away. */
function Terms({ to, kind, value, canAdd, onChange, adding, onAdd }: { to: SendChoice; kind: 'categories' | 'tags'; value: SiteTerm[]; canAdd: boolean; onChange: (next: SiteTerm[]) => void; adding: boolean; onAdd: (name: string) => void }) {
  const ids = useId()
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [found, setFound] = useState<{ search: string; terms: SiteTerm[] } | null>(null)
  const [error, setError] = useState('')
  // The option the arrow keys are on. The box keeps the focus.
  const [at, setAt] = useState(-1)
  const area = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  // One request to the site at a time: a slow one is not joined by more.
  const asking = useRef<Promise<void>>(Promise.resolve())
  const one = kind === 'categories' ? 'category' : 'tag'
  const search = text.trim()

  useEffect(() => {
    if (!open) return
    let gone = false
    // Asked for once typing pauses, and not at all if it has moved on by the time its turn comes.
    const timer = window.setTimeout(() => {
      asking.current = asking.current.then(async () => {
        if (gone) return
        try {
          const got = await api.get<{ terms: SiteTerm[] }>(`/publishing/connections/${to.id}/terms?kind=${kind}&search=${encodeURIComponent(search)}`)
          if (!gone) { setFound({ search, terms: got.terms }); setError(''); setAt(-1) }
        } catch (e) {
          if (!gone) { setFound(null); setError(said(e)); setOpen(false) }
        }
      })
    }, search ? 300 : 0)
    return () => { gone = true; window.clearTimeout(timer) }
  }, [open, search, kind, to.id])

  const same = (t: SiteTerm) => t.name.toLowerCase() === search.toLowerCase()
  const close = () => { setOpen(false); setAt(-1) }
  const show = () => { setError(''); setOpen(true) }
  const pick = (term: SiteTerm) => {
    if (!value.some((t) => t.id === term.id)) onChange([...value, term])
    setText('')
    close()
  }
  const add = () => { onAdd(search); setText(''); close() }
  const chosen = new Set(value.map((t) => t.id))
  const offered = (found?.terms ?? []).filter((t) => !chosen.has(t.id))
  const current = found?.search === search
  const canMake = current && search !== '' && canAdd && ![...(found?.terms ?? []), ...value].some(same)
  const options = [
    ...offered.map((t) => ({ key: String(t.id), label: t.name, act: () => pick(t) })),
    ...(canMake ? [{ key: 'new', label: adding ? 'Adding…' : `Add “${search}” in WordPress`, act: () => { if (!adding) add() } }] : []),
  ]
  const none = found && !options.length ? (search ? `No other ${one} matches.` : `No ${kind} to add.`) : ''
  const enter = () => {
    if (at >= 0) return options[at]?.act()
    // Without the arrows, only what is typed in full.
    const typed = current ? offered.find(same) : undefined
    if (typed) pick(typed)
  }

  return (
    <div
      ref={area} className="grid gap-1.5"
      onBlur={(e) => { if (!area.current?.contains(e.relatedTarget)) close() }}
      onKeyDown={(e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); close(); input.current?.focus() } }}
    >
      <label htmlFor={`${ids}-box`} className={label}>{kind === 'categories' ? 'Categories' : 'Tags'}</label>
      {value.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {value.map((t) => (
            <li key={t.id} className="flex max-w-full items-center gap-1 rounded-lg bg-muted py-0.5 pl-2.5 pr-1 text-[13px]">
              <span className="truncate">{t.name}</span>
              <button
                type="button" aria-label={`Remove ${t.name}`} className="grid size-6 flex-none place-items-center rounded-md text-muted-foreground hover:text-foreground"
                onClick={() => { onChange(value.filter((v) => v.id !== t.id)); input.current?.focus(); close() }}
              ><X className="size-3.5" /></button>
            </li>
          ))}
        </ul>
      )}
      <input
        ref={input} id={`${ids}-box`} className={box} value={text} maxLength={200} autoComplete="off" placeholder={`Find a ${one}`}
        role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={`${ids}-list`} aria-activedescendant={open && options[at] ? `${ids}-${options[at].key}` : undefined}
        onClick={show} onChange={(e) => { setText(e.target.value); show(); setAt(-1) }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            if (!open) return show()
            if (options.length) setAt((n) => (e.key === 'ArrowDown' ? (n + 1) % options.length : (n <= 0 ? options.length : n) - 1))
          }
          if (e.key === 'Enter') { e.preventDefault(); if (open) enter() }
        }}
      />
      {open && !error && (
        // Pressing in the list must not take the focus from the box, or it closes before the click lands.
        <div className="max-h-52 overflow-y-auto rounded-lg p-1 shadow-[inset_0_0_0_1px_var(--border)]" onMouseDown={(e) => e.preventDefault()}>
          <div id={`${ids}-list`} role="listbox" aria-label={kind === 'categories' ? 'Categories on the site' : 'Tags on the site'}>
            {options.map((o, n) => (
              <div
                key={o.key} id={`${ids}-${o.key}`} role="option" aria-selected={n === at} className="nav-item cursor-pointer aria-selected:bg-muted aria-selected:text-foreground" onClick={o.act}
                ref={n === at ? (el) => { el?.scrollIntoView({ block: 'nearest' }) } : undefined}
              ><span className="min-w-0 truncate">{o.label}</span></div>
            ))}
          </div>
          {(!found || none) && <p className={`px-2 py-1 ${quiet}`}>{found ? none : `Asking ${to.name}…`}</p>}
        </div>
      )}
      <span role="status" className="sr-only">{open && found && current ? none || `${options.length} to choose from` : ''}</span>
      {error && <p role="alert" className="text-[12.5px] text-destructive">{error}</p>}
    </div>
  )
}

/** A post that is there already, found by its address or title, for this draft to update. Its button
 *  is `${ids}-button`, and its box `${ids}-box`. */
function LinkPost({ ids, to, busy, onPick, onLeave }: { ids: string; to: SendChoice; busy: boolean; onPick: (post: ListedPost) => void; onLeave: () => void }) {
  const [shown, setShown] = useState(false)
  const [text, setText] = useState('')
  const [found, setFound] = useState<{ search: string; posts: ListedPost[] } | null>(null)
  const [error, setError] = useState('')
  // The option the arrow keys are on. The box keeps the focus.
  const [at, setAt] = useState(-1)
  const input = useRef<HTMLInputElement>(null)
  // One request to the site at a time, as for categories.
  const asking = useRef<Promise<void>>(Promise.resolve())
  const search = text.trim()
  const enough = search.length > 1

  useEffect(() => { if (shown) input.current?.focus() }, [shown])
  useEffect(() => {
    if (!enough) return setFound(null)
    let gone = false
    const timer = window.setTimeout(() => {
      asking.current = asking.current.then(async () => {
        if (gone) return
        try {
          const got = await api.get<{ posts: ListedPost[] }>(`/publishing/connections/${to.id}/posts?search=${encodeURIComponent(search)}`)
          if (!gone) { setFound({ search, posts: got.posts }); setError(''); setAt(-1) }
        } catch (e) {
          if (!gone) { setFound(null); setError(said(e)) }
        }
      })
    }, 300)
    return () => { gone = true; window.clearTimeout(timer) }
  }, [search, enough, to.id])

  if (!shown) return <button type="button" id={`${ids}-button`} className="btn justify-center" disabled={busy} onClick={() => setShown(true)}>Update an existing post</button>
  const close = () => { setShown(false); setText(''); setError(''); onLeave() }
  const posts = found?.posts ?? []
  const current = found?.search === search
  const open = enough && !error
  return (
    <div className="grid gap-1.5" onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); close() } }}>
      <label htmlFor={`${ids}-box`} className={label}>Existing post</label>
      <input
        ref={input} id={`${ids}-box`} className={box} value={text} maxLength={2000} autoComplete="off" placeholder="Paste its address or type its title" disabled={busy}
        role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={`${ids}-list`} aria-activedescendant={open && posts[at] ? `${ids}-${posts[at].id}` : undefined}
        onChange={(e) => { setText(e.target.value); setError(''); setAt(-1) }}
        onKeyDown={(e) => {
          if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && posts.length) {
            e.preventDefault()
            setAt((n) => (e.key === 'ArrowDown' ? (n + 1) % posts.length : (n <= 0 ? posts.length : n) - 1))
          }
          if (e.key === 'Enter') { e.preventDefault(); if (current && posts[at]) onPick(posts[at]) }
        }}
      />
      {open && (
        <div className="max-h-60 overflow-y-auto rounded-lg p-1 shadow-[inset_0_0_0_1px_var(--border)]" onMouseDown={(e) => e.preventDefault()}>
          <div id={`${ids}-list`} role="listbox" aria-label="Posts on the site">
            {posts.map((p, n) => (
              <div
                key={p.id} id={`${ids}-${p.id}`} role="option" aria-selected={n === at} className="grid cursor-pointer gap-0.5 rounded-lg px-2 py-1.5 text-[13.5px] hover:bg-muted aria-selected:bg-muted"
                onClick={() => { if (!busy) onPick(p) }} ref={n === at ? (el) => { el?.scrollIntoView({ block: 'nearest' }) } : undefined}
              >
                <span className="truncate font-medium">{p.title || 'No title'}</span>
                <span className={`truncate ${quiet}`}>{without(p.link)}</span>
                <span className={quiet}>{to.post_types.find((t) => t.type === p.type)?.name ?? p.type} · {STATUS[p.status] ?? p.status}</span>
              </div>
            ))}
          </div>
          {!posts.length && <p className={`px-2 py-1 ${quiet}`}>{current ? 'No post matches.' : `Asking ${to.name}…`}</p>}
        </div>
      )}
      <span role="status" className="sr-only">{open && current ? (posts.length ? `${posts.length} to choose from` : 'No post matches.') : ''}</span>
      {error && <p role="alert" className="text-[12.5px] text-destructive">{error}</p>}
      <button type="button" className="justify-self-start text-[12.5px] font-medium underline underline-offset-2" onClick={close}>Cancel</button>
    </div>
  )
}

function Sent({ briefId, id }: { briefId: string; id: string }) {
  const { data, error } = useLoad(() => api.get<SentPost>(`/publishing/briefs/${briefId}/history/${id}`), [briefId, id])
  if (error) return <p className={quiet}>{error.message}</p>
  if (!data) return <p className={quiet}>Loading…</p>
  const facts = [
    ['Title', data.title], ['Slug', data.slug], ['Status', STATUS[data.status] ?? data.status], ['Excerpt', data.excerpt],
    ['SEO title', data.seo_title], ['Meta description', data.description], ['Social title', data.social_title], ['Social description', data.social_description], ['Social image', data.social_image ? 'One of its own' : ''], ['Categories', data.categories.join(', ')], ['Tags', data.tags.join(', ')],
    ['Images', `${data.images}${data.featured ? ', with a featured image' : ''}`],
  ].filter(([, value]) => value)
  return (
    <div className="grid gap-2 text-[13px]">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        {facts.map(([name, value]) => <div key={name} className="contents"><dt className="text-muted-foreground">{name}</dt><dd className="break-words">{value}</dd></div>)}
      </dl>
      <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-muted p-2.5 text-[12px] leading-snug" aria-label="The content sent">{data.content}</pre>
    </div>
  )
}

function History({ briefId, onClose }: { briefId: string; onClose: () => void }) {
  const { data, error } = useLoad(() => api.get<{ attempts: SendAttempt[] }>(`/publishing/briefs/${briefId}/history`), [briefId])
  const [shown, setShown] = useState<string | null>(null)
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Publishing history</DialogTitle>
          <DialogDescription>Every time this brief was sent, newest first.</DialogDescription>
        </DialogHeader>
        {error && <p role="alert">{error.message}</p>}
        {data && !data.attempts.length && <p className="text-muted-foreground">Nothing has been sent yet.</p>}
        {data && data.attempts.length > 0 && (
          <ul className="box min-w-0 divide-y">
            {data.attempts.map((a, i) => (
              <li key={a.id ?? i} className="grid min-w-0 gap-1 px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-x-2">
                  <span className={`font-medium ${a.error || a.asked ? 'text-over' : ''}`}>{a.sending ? 'Sending' : a.error || a.asked ? 'Not sent' : a.action === 'update' ? `Updated · ${STATUS[a.status] ?? a.status}` : STATUS[a.status] ?? a.status}</span>
                  {a.site && <span className="min-w-0 truncate">{a.site}</span>}
                  {a.link && <OpenPost href={a.link}>View the post</OpenPost>}
                </div>
                {a.at && <span className={quiet} title={new Date(a.at).toLocaleString('en-AU')}>{a.by || 'Someone who has left'}, {ago(a.at)}</span>}
                {a.error && <p className="text-[13px]">{a.error}</p>}
                {a.asked && <p className="text-[13px]">{ASKED[a.asked]}</p>}
                {leftOut(a.left_out).map((text) => <p key={text} className={quiet}>{text}</p>)}
                {a.id && !a.asked && <button type="button" aria-expanded={shown === a.id} className="justify-self-start text-[12.5px] font-medium underline underline-offset-2" onClick={() => setShown(shown === a.id ? null : a.id)}>{shown === a.id ? 'Hide what was sent' : 'What was sent'}</button>}
                {a.id && shown === a.id && <Sent briefId={briefId} id={a.id} />}
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** When a scheduled post goes live, by the site's clock and nobody else's. */
function When({ value, zone, disabled, onChange }: { value: string | null; zone: string; disabled: boolean; onChange: (date: string) => void }) {
  const id = useId()
  const [typed, setTyped] = useState(value ?? '')
  // A year is typed a digit at a time, so one is kept only when it is whole.
  const keep = () => { if (/^20\d\d-/.test(typed) && typed !== value) onChange(typed.slice(0, 16)) }
  return (
    <div className="grid gap-1.5">
      <label htmlFor={id} className={label}>Goes live</label>
      <input id={id} type="datetime-local" className={box} value={typed} disabled={disabled} aria-describedby={`${id}-zone`} onChange={(e) => setTyped(e.target.value)} onBlur={keep} />
      <p id={`${id}-zone`} className={quiet}>By the site’s clock: {zoneName(zone)}.</p>
    </div>
  )
}

/** Where the draft goes in WordPress and how it is filed there, at the foot of the Publishing pane. */
export function WordPressSection({ state, manages, slug, editable, onSlug }: { state: SendState; manages: boolean; slug: string; editable: boolean; onSlug: (slug: string) => void }) {
  const ids = useId()
  const [history, setHistory] = useState(false)
  // Where the keyboard goes once what it was on is gone.
  const [landing, setLanding] = useState<'button' | 'box' | 'linked' | ''>('')
  useEffect(() => {
    if (!landing || state.busy) return
    document.getElementById(`${ids}-find-${landing}`)?.focus()
    setLanding('')
  }, [landing, state.busy, ids])
  const { info, to, row, filing, keep, add, adding, busy, problem, briefId } = state
  if (!briefId) return null
  const past = (info.seen.length > 0 || info.publications.some((p) => p.post || p.error)) && (
    <button type="button" className="btn justify-center" onClick={() => setHistory(true)}>Publishing history</button>
  )
  const heading = <h3 id={`${ids}-heading`} className={label}>WordPress</h3>
  const dialog = history && <History briefId={briefId} onClose={() => setHistory(false)} />

  if (!info.can_send) {
    if (!info.seen.length) return null
    return (
      <section aria-labelledby={`${ids}-heading`} className="grid gap-2 border-t pt-4" data-testid="wordpress-section">
        {heading}
        {info.seen.map((s, i) => (
          <p key={i} className="flex flex-wrap items-center gap-x-2 text-[14px]"><span>{s.site} · {STATUS[s.status] ?? s.status}</span>{s.link && <OpenPost href={s.link}>View the post</OpenPost>}</p>
        ))}
        {past}
        {dialog}
      </section>
    )
  }
  if (!to) {
    if (!manages) return null
    return (
      <section aria-labelledby={`${ids}-heading`} className="grid gap-1.5 border-t pt-4" data-testid="wordpress-section">
        {heading}
        <p className="text-[13px] text-muted-foreground">Connect a WordPress site in <Link to="/settings/integrations" className="font-medium text-foreground underline underline-offset-2">Settings → Integrations</Link>.</p>
        {past}
        {dialog}
      </section>
    )
  }
  const type = to.post_types.find((t) => t.type === filing.post_type)
  const post = row?.post
  const current = standing(post?.status)
  const offered = statusesFor(to, filing.post_type, current)
  // Published or private: an update leaves that alone. Also one this person may not change.
  const status = endsAs(filing.status, current)
  const fixed = current !== '' && offered.length === 1
  // The time it has there already, when it was scheduled in WordPress.
  const goesAt = filing.status === 'future' && !fixed ? filing.date : post?.date ?? filing.date
  // Only when WordPress changed it: offered until the draft has it.
  const changed = post && post.slug && !(post.linked && !post.asked_slug) && post.slug !== post.asked_slug && post.slug !== savedSlug(slug) ? post.slug : ''
  const off = !editable || busy
  return (
    <section aria-labelledby={`${ids}-heading`} className="grid gap-3 border-t pt-4" data-testid="wordpress-section">
      {heading}
      <div className="grid gap-1.5">
        <label htmlFor={`${ids}-to`} className={label}>Send to</label>
        <select id={`${ids}-to`} className={box} value={to.id} disabled={off} onChange={(e) => keep(e.target.value, {})}>
          {info.connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        {to.stopped && <p className="text-[12.5px] text-over">{NEEDS_RECONNECTING}</p>}
      </div>
      <div className="grid grid-cols-2 gap-2">
        <div className="grid min-w-0 gap-1.5">
          <label htmlFor={`${ids}-type`} className={label}>Type</label>
          <select id={`${ids}-type`} className={box} value={filing.post_type} disabled={off || Boolean(post)} onChange={(e) => keep(to.id, { post_type: e.target.value })}>
            {!type && <option value={filing.post_type}>{filing.post_type}</option>}
            {to.post_types.map((t) => <option key={t.type} value={t.type}>{t.name}</option>)}
          </select>
        </div>
        <div className="grid min-w-0 gap-1.5">
          <label htmlFor={`${ids}-status`} className={label}>Status</label>
          <select id={`${ids}-status`} className={box} value={status} disabled={off || fixed} onChange={(e) => keep(to.id, { status: e.target.value })}>
            {/* Someone who may has chosen it, or WordPress has. */}
            {!offered.includes(status) && <option value={status}>{STATUS[status] ?? status}</option>}
            {offered.map((s) => <option key={s} value={s}>{STATUS[s] ?? s}</option>)}
          </select>
        </div>
      </div>
      {status === 'future' && (offered.includes('future') && !fixed
        ? <When key={`${to.id}-${filing.date}`} value={goesAt} zone={to.time_zone} disabled={off} onChange={(date) => keep(to.id, { status: 'future', date })} />
        : goesAt && <p className="text-[13px]">Goes live {siteTime(goesAt, to.time_zone)}</p>)}
      <fieldset disabled={off} className="grid min-w-0 gap-3">
        {type?.taxonomies.includes('category') && <Terms key={`${to.id}-categories`} to={to} kind="categories" value={filing.categories} canAdd={to.can_add_categories} adding={adding} onAdd={(name) => void add(to, 'categories', name)} onChange={(categories) => keep(to.id, { categories })} />}
        {type?.taxonomies.includes('post_tag') && <Terms key={`${to.id}-tags`} to={to} kind="tags" value={filing.tags} canAdd adding={adding} onAdd={(name) => void add(to, 'tags', name)} onChange={(tags) => keep(to.id, { tags })} />}
      </fieldset>
      {problem && <p role="alert" className="text-[12.5px] text-destructive">{problem}</p>}
      {!post && editable && !to.stopped && <LinkPost key={to.id} ids={`${ids}-find`} to={to} busy={busy} onPick={(p) => void state.link(to.id, p).then((row) => setLanding(row ? 'linked' : 'box'))} onLeave={() => setLanding('button')} />}
      {post && onlyLinked(row!) && (
        <div id={`${ids}-find-linked`} tabIndex={-1} className="flex flex-wrap items-center gap-2 text-[13.5px]" data-testid="linked">
          <span className="min-w-0 break-words [overflow-wrap:anywhere]">Linked to <OpenPost href={post.link || post.edit_link}><span className="break-all">{without(post.link || post.edit_link)}</span></OpenPost></span>
          {editable && post.can_unlink && <button type="button" className="btn" disabled={busy} onClick={() => void state.unlink(to.id).then((row) => { if (row) setLanding('button') })}>Unlink</button>}
        </div>
      )}
      {post && !onlyLinked(row!) && <p className="flex flex-wrap items-center gap-x-2 text-[13.5px]"><span>{post.status in AS ? `Sent${sentAs(post, to.time_zone)}` : post.status === 'trash' ? ASKED.trashed : post.status === 'deleted' ? ASKED.deleted : `It is “${post.status}” in WordPress`}{row?.sent_at && post.status in AS && `, ${ago(row.sent_at)}`}</span>{post.status !== 'deleted' && <OpenPost href={post.edit_link}>Open in WordPress</OpenPost>}</p>}
      {changed && (
        <div className="flex flex-wrap items-center gap-2 text-[13px]">
          <span className="min-w-0 break-words">WordPress changed the slug to <span className="font-medium">{changed}</span></span>
          {editable && <button type="button" className="btn" onClick={() => onSlug(changed)}>Use this</button>}
        </div>
      )}
      {past}
      {dialog}
    </section>
  )
}
