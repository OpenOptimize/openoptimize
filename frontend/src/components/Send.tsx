import { useEffect, useState, type ReactNode } from 'react'
import type { JSONContent } from '@tiptap/react'
import type { PageMeta } from '@openoptimize/scorer'
import { Check, Copy, ExternalLink, Send as SendIcon, TriangleAlert } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { ImageAddresses } from '@/lib/image-address'
import { draftImages, featuredOf, socialImageOf, type Properties } from '@/lib/properties'
import { api } from '@/lib/api'
import { endsAs, goesLive, siteTime, standing, whyNotLive } from '@/lib/publish'
import { ASKED, DEFAULTS, leftOut, sentAs, seoNames, STATUS, type SendState } from '@/lib/sending'
import type { Asks, SendAnswers, SeoField } from '@/lib/types'
import { savedSlug, slugOf } from '@/lib/slug'

/** The page as it is on the screen now. */
export type SendPage = { doc: JSONContent; meta: PageMeta; slug: string; keyword: string; props: Properties; addresses: ImageAddresses }

const link = 'inline-flex items-center gap-1 font-medium text-foreground underline underline-offset-2'
const primary = 'flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

export function OpenPost({ href, children }: { href: string; children: ReactNode }) {
  return <a className={link} href={href} target="_blank" rel="noreferrer">{children}<ExternalLink className="size-3 flex-none" aria-hidden /></a>
}

export function CopyText({ text, what }: { text: string; what: string }) {
  const [said, setSaid] = useState('')
  const copy = async () => {
    const ok = await navigator.clipboard.writeText(text).then(() => true, () => false)
    setSaid(ok ? 'Copied' : 'Could not copy')
    window.setTimeout(() => setSaid(''), 1800)
  }
  return <button type="button" className="btn" onClick={() => void copy()}>{said === 'Copied' ? <Check className="size-4 text-good" /> : <Copy className="size-4" />}{said || `Copy ${what}`}</button>
}

export function SendButton({ state, onOpen }: { state: SendState; onOpen: () => void }) {
  if (!state.info.can_send || !state.to) return null
  const label = state.row?.post ? 'Update in WordPress' : 'Send to WordPress'
  return (
    <button type="button" disabled={state.busy} title={label} onClick={() => { state.clear(); onOpen() }}
      className="flex h-8 flex-none items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 text-[13px] font-medium hover:bg-accent disabled:opacity-60 max-sm:px-2">
      <SendIcon className="size-3.5" aria-hidden /><span className="max-xl:sr-only">{label}</span>
    </button>
  )
}

/** The SEO fields the site can't take, or did not keep, to paste in by hand. */
function SeoByHand({ page, fields }: { page: SendPage; fields: SeoField[] }) {
  // An image can't be pasted: it is named in the text beside this.
  const texts = { title: page.meta.title, description: page.meta.description, social_title: page.props.socialTitle, social_description: page.props.socialDescription, social_image: '' }
  const shown = fields.filter((f) => texts[f].trim())
  if (!shown.length) return null
  return (
    <div className="flex flex-wrap gap-2">
      {shown.map((f) => <CopyText key={f} text={texts[f].trim()} what={seoNames([f])} />)}
    </div>
  )
}

const without = (address: string) => address.replace(/^https?:\/\//, '').replace(/\/$/, '')

/** The send stopped before writing anything: what it found, and what can be done about it. `going`
 *  is what overwriting it puts live, and where and when, which has to be `ready` to be read first.
 *  `starts` is whether a new post would be a draft instead of live. `barred` is why this person can't. */
function Choose({ asks, live, starts, going, ready, barred, busy, onSend, onCancel }: { asks: Asks; live: boolean; starts: boolean; going: ReactNode; ready: boolean; barred: string; busy: boolean; onSend: (answers: SendAnswers) => void; onCancel: () => void }) {
  const changed = asks.why === 'changed' || asks.why === 'unsure'
  return (
    <>
      <div className="grid gap-2" role="alert">
        <p className="font-medium">{ASKED[asks.why]}</p>
        {changed && (
          <p className="text-muted-foreground">
            {asks.keeps_versions
              ? 'If you overwrite it, WordPress keeps the text there now among the post’s revisions.'
              : 'WordPress has no old version of this post, so what is there now would be lost if you overwrite it.'}
          </p>
        )}
        {live && <p className="text-muted-foreground">{changed ? 'It is live, so overwriting changes ' : 'Updating it changes '}{asks.link ? <OpenPost href={asks.link}><span className="break-all">{without(asks.link)}</span></OpenPost> : 'the live page'} at once.</p>}
        {changed && going}
        {barred && (changed || asks.why === 'live') && <p>{barred}</p>}
        {(asks.why === 'trashed' || asks.why === 'deleted') && <p className="text-muted-foreground">Nothing was sent. A new post can take its place{asks.why === 'trashed' ? ', and the one in the Trash stays there' : ''}.{starts && ' It starts as a draft, for you to publish once it is there.'}</p>}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <button type="button" className="btn mr-auto" disabled={busy} onClick={onCancel}>Cancel</button>
        {changed && <button type="button" className="btn" disabled={busy} onClick={() => onSend({ as_new: true })}>Send as a new draft</button>}
        {changed && !barred && <button type="button" className={primary} disabled={busy || !ready} onClick={() => onSend({ overwrite: asks.version, live })}>Overwrite</button>}
        {asks.why === 'live' && !barred && <button type="button" className={primary} disabled={busy} onClick={() => onSend({ live: true })}>Update the live page</button>}
        {(asks.why === 'trashed' || asks.why === 'deleted') && <button type="button" className={primary} disabled={busy} onClick={() => onSend({ as_new: true })}>Send as a new post</button>}
      </div>
    </>
  )
}

/** Where a post will be once it is live, asked of the site when `ask` is set. Null while it is. */
function useAddress(briefId: string | undefined, connection: string | undefined, slug: string, changes: string, ask: boolean) {
  const [found, setFound] = useState<string | null>(null)
  useEffect(() => {
    if (!ask || !briefId || !connection) return
    let gone = false
    setFound(null)
    api.get<{ address: string }>(`/publishing/briefs/${briefId}/connections/${connection}/address?slug=${encodeURIComponent(slug)}`)
      .then((got) => got.address, () => '')
      .then((address) => { if (!gone) setFound(address) })
    return () => { gone = true }
  }, [briefId, connection, slug, changes, ask])
  return found
}

/** The confirm step: what will be sent, as the Publishing pane and the draft hold it. No fields of its own. */
/** `asked` opens it at the question the last send stopped to ask. */
export function SendDialog({ state, page, open, asked, onOpenChange, onChange }: { state: SendState; page: SendPage; open: boolean; asked: boolean; onOpenChange: (open: boolean) => void; onChange: () => void }) {
  const { to, row, filing, busy, adding, problem, send } = state
  // Whether Send was pressed since it opened, so a failure from before is not shown as this one's.
  const [pressed, setSent] = useState(false)
  // The answers given with the last press, for trying the same again.
  const [answers, setAnswers] = useState<SendAnswers>({})
  const there = row?.post
  const current = standing(there?.status)
  const live = current === 'publish'
  const ends = endsAs(filing.status, current)
  // It goes live, or on or off the calendar, because of this send.
  const going = goesLive(ends) && (ends !== current || ends === 'future')
  const own = savedSlug(page.slug)
  const address = useAddress(state.briefId, to?.id, own, `${filing.post_type} ${ends} ${filing.date} ${there?.slug} ${row?.asks?.version}`, open && going)
  if (!to) return null
  const sent = pressed || asked
  const press = (given: SendAnswers) => { setSent(true); setAnswers(given); void send(to.id, filing, given) }
  const close = () => { setSent(false); setAnswers({}); onOpenChange(false) }
  const failed = busy ? '' : problem || (sent && row?.error)
  const asks = !busy && sent && !failed ? row?.asks : null
  const type = to.post_types.find((t) => t.type === filing.post_type)
  const takes = (taxonomy: string) => type?.taxonomies.includes(taxonomy) ?? false
  const featured = featuredOf(page.props, page.doc, page.addresses)
  const outside = new Set(draftImages(page.doc).filter((i) => i.id === null).map((i) => i.src)).size
  const excerpt = page.props.excerpt.trim() || (to.description_as_excerpt ? page.meta.description.trim() : '')
  const { socialTitle, socialDescription, socialImage } = page.props
  const set: [SeoField, unknown][] = [['title', page.meta.title.trim()], ['description', page.meta.description.trim()], ['social_title', socialTitle.trim()], ['social_description', socialDescription.trim()], ['social_image', socialImage]]
  const seo = set.flatMap(([field, value]) => (value ? [field] : []))
  // Blank ones aren't sent, so they aren't listed.
  const social = to.seo === 'no' ? [] : seo.filter((f) => f.startsWith('social_'))
  const warnings = [
    ...(own ? [] : [`There is no slug, so the keyword’s is used: ${slugOf(page.keyword) || 'WordPress will make one'}.`]),
    ...(featured ? [] : ['There is no featured image.']),
    ...(featured && !featured.own ? ['The featured image is on another website, so it won’t be set.'] : []),
    ...(outside ? [outside === 1 ? 'One image is from another website and will stay there.' : `${outside} images are from other websites and will stay there.`] : []),
    ...(to.seo === 'unconfirmed' && seo.length ? [`This site can’t confirm the ${seoNames(seo)}, so check ${seo.length > 1 ? 'them' : 'it'} after sending.`] : []),
  ]
  const facts: [string, ReactNode][] = [
    ['Type', type?.name ?? filing.post_type],
    ['Status', current && ends === current && goesLive(ends) && !going ? `Stays ${STATUS[ends].toLowerCase()}` : STATUS[ends] ?? ends],
    ...(takes('category') ? [['Categories', filing.categories.map((c) => c.name).join(', ') || 'The site’s default'] as [string, ReactNode]] : []),
    ...(takes('post_tag') ? [['Tags', filing.tags.map((c) => c.name).join(', ') || 'None'] as [string, ReactNode]] : []),
    ['Slug', <span className="break-all">{own || slugOf(page.keyword) || 'Made by WordPress'}</span>],
    ['Featured image', featured ? <img src={featured.shown} alt={featured.alt || 'Featured image'} className="h-14 rounded-lg object-cover shadow-[inset_0_0_0_1px_var(--border)]" /> : 'None'],
    ['Excerpt', excerpt || 'None'],
    ...(social.includes('social_title') ? [['Social title', socialTitle.trim()] as [string, ReactNode]] : []),
    ...(social.includes('social_description') ? [['Social description', socialDescription.trim()] as [string, ReactNode]] : []),
    ...(social.includes('social_image') ? [['Social image', <img src={socialImageOf(page.props, page.doc, page.addresses)!.shown} alt="Social image" className="h-14 rounded-lg object-cover shadow-[inset_0_0_0_1px_var(--border)]" />] as [string, ReactNode]] : []),
  ]
  const barred = goesLive(ends) ? whyNotLive(to, filing.post_type) : ''
  // The date it already has there, when nobody has chosen another here.
  const date = filing.status === 'future' ? filing.date : there?.date ?? null
  const undated = ends === 'future' && !date
  const doing = ends === 'publish' ? 'Publish now' : ends === 'private' ? 'Publish privately' : 'Schedule'
  const where = address === null ? 'an address that is being looked up' : address ? <span className="font-medium break-words [overflow-wrap:anywhere]">{without(address)}</span> : 'an address WordPress will choose'
  // Said before anything goes live, whichever button does it.
  const goingLive = !going || barred ? null : undated ? <p>Choose when it goes live in Publishing first.</p> : (
    <p data-testid="going-live">
      {ends === 'publish' && <>This publishes it on <span className="font-medium">{to.name}</span> at once, for anyone to see, at {where}.</>}
      {ends === 'private' && <>This publishes it on <span className="font-medium">{to.name}</span> at {where}. Only people who log in to WordPress and may see private posts will see it.</>}
      {ends === 'future' && <>WordPress will publish it on <span className="font-medium">{to.name}</span> on <span className="font-medium">{siteTime(date!, to.time_zone)}</span>, at {where}.</>}
      {address && !current.match(/^(future|publish|private)$/) && ' WordPress adds a number if another post has that address.'}
    </p>
  )
  const ready = !undated && !(going && address === null)
  const post = pressed && !busy && !failed && !asks ? there : null
  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) onOpenChange(true); else close() }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{post ? 'Sent to WordPress' : there ? 'Update in WordPress' : 'Send to WordPress'}</DialogTitle>
          <DialogDescription className="break-words">{to.name} · {without(to.address)}</DialogDescription>
        </DialogHeader>
        {post
          ? (
            <div className="grid gap-3" role="status">
              <p><span className="font-medium text-good">Sent</span>{sentAs(post, to.time_zone)}. <OpenPost href={post.edit_link}>Open in WordPress</OpenPost></p>
              {leftOut(row!.left_out).map((text) => <p key={text} className="text-muted-foreground">{text}</p>)}
              <SeoByHand page={page} fields={row!.left_out.seo ?? []} />
              <button type="button" className={`ml-auto ${primary}`} onClick={close}>Done</button>
            </div>
          )
          : asks ? <Choose asks={asks} live={live} starts={going} barred={barred} going={goingLive} ready={ready} busy={busy} onSend={press} onCancel={close} /> : (
            <>
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2">
                {facts.map(([name, value]) => <div key={name} className="contents"><dt className="text-muted-foreground">{name}</dt><dd className="line-clamp-3 break-words">{value}</dd></div>)}
              </dl>
              {live && there?.link && !failed && <p>This post is live at <OpenPost href={there.link}><span className="break-all">{without(there.link)}</span></OpenPost>. Updating it changes that page at once.</p>}
              {goingLive}
              {barred && <p>{barred}</p>}
              {warnings.length > 0 && (
                <ul className="grid gap-1.5 text-[13px] text-muted-foreground" aria-label="Before you send">
                  {warnings.map((text) => <li key={text} className="flex gap-2"><TriangleAlert className="mt-0.5 size-3.5 flex-none text-warn" aria-hidden /><span className="min-w-0 break-words">{text}</span></li>)}
                </ul>
              )}
              {to.seo === 'no' && seo.length > 0 && (
                <div className="grid gap-2">
                  <p className="text-[13px] text-muted-foreground">This site has no SEO plugin that takes the {seoNames(seo)}. Add {seo.length > 1 ? 'them' : 'it'} by hand.</p>
                  <SeoByHand page={page} fields={seo} />
                </div>
              )}
              {busy && sent && <p role="status">{row?.progress || 'Saving the draft'}…</p>}
              {failed && <p role="alert" className="rounded-[10px] bg-(--over-bg) px-3 py-2 text-(--over-fg)">{failed}</p>}
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" className="btn" disabled={busy} onClick={() => { setSent(false); setAnswers({}); onChange() }}>Change in Publishing</button>
                <button type="button" className={`ml-auto ${primary}`} disabled={busy || adding || barred !== '' || !ready} onClick={() => press(failed && sent ? answers : { live })}>{busy ? 'Sending…' : adding ? 'Adding…' : failed ? 'Try again' : going ? doing : live ? 'Update the live page' : there ? 'Update' : 'Send'}</button>
              </div>
            </>
          )}
      </DialogContent>
    </Dialog>
  )
}

/** How each send stands, in a row under the header. */
export function SendNote({ state, quiet, onChoose }: { state: SendState; quiet: boolean; onChoose: (connection: string) => void }) {
  const { info, problem, send, busy, adding } = state
  const shown = info.publications.flatMap((p) => { const to = info.connections.find((c) => c.id === p.connection); return to && (p.sending || p.error || p.asks || p.post) ? [{ ...p, to }] : [] })
  if (!shown.length && (!problem || quiet)) return null
  return (
    <div className="grid flex-none gap-1 border-b px-4 py-1.5 text-[12.5px] text-muted-foreground max-sm:px-3" role="status" data-testid="send-status">
      {shown.map((r) => (
        <div key={r.connection} className="flex flex-wrap items-center gap-x-2">
          {r.sending
            ? <span>Sending to {r.to.name} · {r.progress}</span>
            : r.asks && !r.error
              ? <>
                <span><span className="text-over">Not sent</span> to {r.to.name}. {ASKED[r.asks.why]}</span>
                <button type="button" className="font-medium text-foreground underline underline-offset-2 disabled:opacity-60" disabled={busy} onClick={() => onChoose(r.connection)}>Choose what to do</button>
              </>
            : r.post && !r.error
              ? <>
                <span><span className="font-medium text-good">Sent</span> to {r.to.name}{sentAs(r.post, r.to.time_zone)}</span>
                <OpenPost href={r.post.edit_link}>Open in WordPress</OpenPost>
                {leftOut(r.left_out).map((text) => <span key={text} className="basis-full">{text}</span>)}
              </>
              : <>
                <span className="text-over">Not sent to {r.to.name}. {r.error}</span>
                <button type="button" className="font-medium text-foreground underline underline-offset-2 disabled:opacity-60" disabled={busy || adding} onClick={() => {
                  const filing = { ...DEFAULTS, ...r.settings }
                  // What it does is confirmed first, as the choices may have changed since.
                  if (goesLive(endsAs(filing.status, standing(r.post?.status)))) onChoose(r.connection)
                  else void send(r.connection, filing)
                }}>Try again</button>
              </>}
        </div>
      ))}
      {/* While the dialog is open it says this itself. */}
      {problem && !quiet && <span className="text-over" role="alert">{problem}</span>}
    </div>
  )
}
