import { useEffect, useState, type ReactNode } from 'react'
import { TestOffer } from '@/components/site/TestOffer'
import type { JSONContent } from '@tiptap/react'
import type { PageMeta } from '@openoptimize/scorer'
import { Check, Copy, ExternalLink, Send as SendIcon, TriangleAlert } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { ImageAddresses } from '@/lib/image-address'
import { draftImages, featuredOf, socialImageOf, type Properties } from '@/lib/properties'
import { api, ApiError } from '@/lib/api'
import { endsAs, goesLive, hasAddress, kindOf, moving, plainly, siteTime, standing, wantedFor, whyNotLive } from '@/lib/publish'
import { ASKED, askedOf, DEFAULTS, leftOut, onlyLinked, sentAs, seoNames, STATUS, UNREAD, type SendState } from '@/lib/sending'
import type { Asks, FoundPost, SeenPost, SendAhead, SendAnswers, SeoField } from '@/lib/types'
import { savedSlug, slugOf } from '@/lib/slug'

/** The page as it is on the screen now. */
export type SendPage = { doc: JSONContent; meta: PageMeta; slug: string; keyword: string; props: Properties; addresses: ImageAddresses }

const link = 'inline-flex items-center gap-1 font-medium text-foreground underline underline-offset-2'
/** A window's buttons: in a row, or on a phone one above another with the last on top. */
const buttons = 'flex flex-col-reverse gap-2 *:w-full *:justify-center sm:flex-row sm:flex-wrap sm:items-center sm:justify-end sm:*:w-auto'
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

export const without = (address: string) => address.replace(/^https?:\/\//, '').replace(/\/$/, '')

/** That a page would move, and from where to where. Nothing if it stays put. */
function Moves({ to, live }: { to: ReturnType<typeof moving>; live: boolean }) {
  if (!to) return null
  return <p className="break-words [overflow-wrap:anywhere]" data-testid="address-moves">Its {live && 'live '}address would change from <span className="font-medium">{without(to.was)}</span> to <span className="font-medium">{without(to.now)}</span>.</p>
}

/** Which post it is: its title, address, and what it is. */
function Named({ title, link, what }: { title: string; link: string; what?: string }) {
  return (
    <div className="grid gap-0.5 rounded-[10px] bg-muted px-3 py-2">
      <p className="font-medium break-words">{title || 'No title'}</p>
      {link && <p className="min-w-0 text-[13px]"><OpenPost href={link}><span className="break-all">{without(plainly(link))}</span></OpenPost></p>}
      {what && <p className="text-[13px] text-muted-foreground">{what}</p>}
    </div>
  )
}

/** A post that is there already, which this draft may be meant for, and what can be done about it.
 *  `kind` is its type's name, `wanted` the type a new one would be, and `address` where that would
 *  be. `replaces` is what updating it writes over, and `becomes` what that does to its status.
 *  `barred` is why this person can't update it. */
function Exists({ found, kind, wanted, address, own, replaces, becomes, barred }: { found: FoundPost; kind: string; wanted: string; address: string; own: string; replaces: string; becomes: string; barred: string }) {
  const live = found.status === 'publish'
  const what = found.type === 'page' ? 'page' : 'post'
  const source = found.by === 'source'
  const can = found.can_update && !barred
  // Said only when it is known: a site's addresses can keep two with one slug apart.
  const shared = found.type !== wanted && address !== '' && without(plainly(address)) === without(plainly(found.link))
  return (
    <div className="grid gap-2.5" data-testid="exists">
      <p className="font-medium">{source ? 'This draft came from a page on this site.' : found.by === 'near' ? `This ${what} has the same address as the one this draft came from, except for the part after “?”.` : `Another ${what} has the same slug.`}</p>
      <Named title={found.title} link={found.link} what={`${kind} · ${STATUS[found.status] ?? found.status}`} />
      {found.by === 'slug' && found.type === wanted && !found.nested && <p className="text-muted-foreground">WordPress would add a number to a new draft’s slug.</p>}
      {!source && shared && <p className="text-muted-foreground">A new one would have the same address, and visitors would see only one of them.</p>}
      {can && (
        <p className="text-muted-foreground">
          Updating replaces its {replaces}. {found.keeps_versions ? 'WordPress keeps the old title and text.' : 'WordPress keeps no old version, so what is there now can’t be got back.'} Anything not listed here stays as it is.
        </p>
      )}
      {can && hasAddress(found.status) && <Moves live={live} to={moving(found.link, found.slug, own)} />}
      {can && becomes && <p>{becomes}</p>}
      {found.other && <p>The brief “{found.other}” last sent to it.</p>}
      {!found.can_update ? <p>The WordPress user this site is connected as can’t edit it.</p> : barred && <p>{barred}</p>}
    </div>
  )
}

/** The send stopped before writing anything: what it found, and what can be done about it. `going`
 *  is what overwriting it puts live, and where and when, which has to be `ready` to be read first.
 *  `starts` is whether a new post would be a draft instead of live, and `moved` where a live one
 *  would go. `barred` is why this person can't. */
function Choose({ asks, said, live, starts, moved, going, ready, barred, busy, onSend, onCancel }: { asks: Asks; said: string; live: boolean; starts: boolean; moved: ReturnType<typeof moving>; going: ReactNode; ready: boolean; barred: string; busy: boolean; onSend: (answers: SendAnswers) => void; onCancel: () => void }) {
  const changed = asks.why === 'changed' || asks.why === 'unsure'
  return (
    <>
      <div className="grid gap-2" role="alert">
        <p className="font-medium">{said}</p>
        {changed && (
          <p className="text-muted-foreground">
            {asks.keeps_versions
              ? 'If you overwrite it, WordPress keeps the text there now among the post’s revisions.'
              : 'WordPress has no old version of this post, so what is there now would be lost if you overwrite it.'}
          </p>
        )}
        {live && <p className="text-muted-foreground">{changed ? 'It is live, so overwriting changes ' : 'Updating it changes '}{asks.link ? <OpenPost href={asks.link}><span className="break-all">{without(asks.link)}</span></OpenPost> : 'the live page'} at once.</p>}
        {(changed || asks.why === 'live') && !barred && <Moves live={live} to={moved} />}
        {changed && going}
        {barred && (changed || asks.why === 'live') && <p>{barred}</p>}
        {(asks.why === 'trashed' || asks.why === 'deleted') && <p className="text-muted-foreground">Nothing was sent. A new post can take its place{asks.why === 'trashed' ? ', and the one in the Trash stays there' : ''}.{starts && ' It starts as a draft, for you to publish once it is there.'}</p>}
      </div>
      <div className={buttons}>
        <button type="button" className="btn sm:mr-auto" disabled={busy} onClick={onCancel}>Cancel</button>
        {changed && <button type="button" className="btn" disabled={busy} onClick={() => onSend({ as_new: true })}>Send as a new draft</button>}
        {changed && !barred && <button type="button" className={primary} disabled={busy || !ready} onClick={() => onSend({ overwrite: asks.version, live })}>{live ? 'Overwrite the live page' : 'Overwrite'}</button>}
        {asks.why === 'live' && !barred && <button type="button" className={primary} disabled={busy} onClick={() => onSend({ live: true })}>{live ? 'Update the live page' : 'Update the post'}</button>}
        {(asks.why === 'trashed' || asks.why === 'deleted') && <button type="button" className={primary} disabled={busy} onClick={() => onSend({ as_new: true })}>Send as a new post</button>}
      </div>
    </>
  )
}

const UNTOLD: SendAhead = { address: '', found: null, missing: '', unchecked: false }

/** What the site says before anything is sent, asked when `ask` is set: where the post will be once it
 *  is live, and for a `first` send whether it is there already. Null while it is asked. */
function useAhead(briefId: string | undefined, connection: string | undefined, slug: string, changes: string, ask: boolean, first: boolean) {
  const [told, setTold] = useState<SendAhead | null>(null)
  useEffect(() => {
    if (!ask || !briefId || !connection) return
    let gone = false
    setTold(null)
    api.get<SendAhead>(`/publishing/briefs/${briefId}/connections/${connection}/address?slug=${encodeURIComponent(slug)}`)
      // A site that needs reconnecting is said by the send, in its own words.
      .then((got) => ({ ...UNTOLD, ...got }), (e) => ({ ...UNTOLD, unchecked: first && !(e instanceof ApiError && e.status === 409) }))
      .then((got) => { if (!gone) setTold(got) })
    return () => { gone = true }
  }, [briefId, connection, slug, changes, ask, first])
  return told
}

/** The confirm step: what will be sent, as the Publishing pane and the draft hold it. No fields of its own. */
/** `asked` opens it at the question the last send stopped to ask. */
export function SendDialog({ state, page, open, asked, onOpenChange, onChange }: { state: SendState; page: SendPage; open: boolean; asked: boolean; onOpenChange: (open: boolean) => void; onChange: () => void }) {
  const { to, row, filing, busy, adding, problem, send } = state
  // Whether Send was pressed since it opened, so a failure from before is not shown as this one's.
  const [pressed, setSent] = useState(false)
  // The answers given with the last press, for trying the same again.
  const [answers, setAnswers] = useState<SendAnswers>({})
  // Counts the times it was asked to look through the site again.
  const [looks, setLooks] = useState(0)
  const [dismissed, setDismissed] = useState(false)
  // The status of the new post that was asked for, while it is on its way or after it failed.
  const [fresh, setFresh] = useState('')
  const there = row?.post
  const sent = pressed || (asked && !dismissed)
  const failed = busy ? '' : problem || (sent && row?.error)
  const asks = !busy && sent && !failed ? row?.asks : null
  const anew = answers.as_new && (busy || failed) ? fresh : ''
  const current = anew ? '' : standing(there?.status)
  const live = current === 'publish'
  const ends = anew || endsAs(filing.status, current)
  // It goes live, or on or off the calendar, because of this send.
  const going = goesLive(ends) && (ends !== current || ends === 'future')
  const own = savedSlug(page.slug)
  const looking = open && (going || !there)
  const ahead = useAhead(state.briefId, to?.id, own, `${filing.post_type} ${ends} ${filing.date} ${there?.slug} ${row?.asks?.version} ${looks}`, looking, !there)
  const address = ahead?.address ?? null
  if (!to) return null
  const press = (given: SendAnswers) => {
    // As the server has it: a draft, unless it takes the place of one that is gone.
    if (given.as_new && !(failed && answers.as_new)) setFresh(!there || asks?.why === 'changed' || asks?.why === 'unsure' || goesLive(filing.status) ? 'draft' : filing.status)
    setSent(true)
    setAnswers(given)
    void send(to.id, filing, given)
  }
  const reset = () => { setSent(false); setAnswers({}) }
  const close = () => { reset(); setDismissed(false); onOpenChange(false) }
  const lookAgain = () => { reset(); setDismissed(true); setLooks((n) => n + 1) }
  // One the send found, or else one found on opening this.
  const found = asks ? (asks.why === 'exists' ? asks.found ?? null : null) : there || busy || failed ? null : ahead?.found ?? null
  const unchecked = asks ? asks.why === 'unchecked' : !there && !busy && !failed && !found && Boolean(ahead?.unchecked)
  const seen: SeenPost | null | undefined = unchecked ? (asks ? asks.seen : ahead?.seen) : null
  // The page it came from, when there is no post there.
  const gone = !found && !unchecked && !there && !busy ? ahead?.missing ?? '' : ''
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
  // A post that was there before the draft keeps its address while the draft has no slug.
  const slug = own || (there?.linked && !anew ? there.slug : '')
  // One it asked for before is not asked for again.
  const next = slug || slugOf(page.keyword)
  const moved = hasAddress(current) && next !== there!.asked_slug ? moving(there!.link, there!.slug, next) : null
  const warnings = [
    ...(slug || found ? [] : [`There is no slug, so the keyword’s is used: ${slugOf(page.keyword) || 'WordPress will make one'}.`]),
    ...(featured || found ? [] : ['There is no featured image.']),
    ...(featured && !featured.own ? ['The featured image is on another website, so it won’t be set.'] : []),
    ...(outside ? [outside === 1 ? 'One image is from another website and will stay there.' : `${outside} images are from other websites and will stay there.`] : []),
    ...(to.seo === 'unconfirmed' && seo.length ? [`This site can’t confirm the ${seoNames(seo)}, so check ${seo.length > 1 ? 'them' : 'it'} after sending.`] : []),
  ]
  // These three depend on what is chosen about the post that was found.
  const placed: [string, ReactNode][] = found ? [] : [
    ['Type', type?.name ?? filing.post_type],
    ['Status', unchecked ? STATUS.draft : current && ends === current && goesLive(ends) && !going ? `Stays ${STATUS[ends].toLowerCase()}` : STATUS[ends] ?? ends],
    ['Slug', <span className="break-all">{slug || slugOf(page.keyword) || 'Made by WordPress'}</span>],
  ]
  const all: [string, ReactNode][] = [
    ...placed,
    ...(takes('category') ? [['Categories', filing.categories.map((c) => c.name).join(', ') || 'The site’s default'] as [string, ReactNode]] : []),
    ...(takes('post_tag') ? [['Tags', filing.tags.map((c) => c.name).join(', ') || 'None'] as [string, ReactNode]] : []),
    ['Featured image', featured ? <img src={featured.shown} alt={featured.alt || 'Featured image'} className="h-14 rounded-lg object-cover shadow-[inset_0_0_0_1px_var(--border)]" /> : 'None'],
    ['Excerpt', excerpt || 'None'],
    ...(social.includes('social_title') ? [['Social title', socialTitle.trim()] as [string, ReactNode]] : []),
    ...(social.includes('social_description') ? [['Social description', socialDescription.trim()] as [string, ReactNode]] : []),
    ...(social.includes('social_image') ? [['Social image', <img src={socialImageOf(page.props, page.doc, page.addresses)!.shown} alt="Social image" className="h-14 rounded-lg object-cover shadow-[inset_0_0_0_1px_var(--border)]" />] as [string, ReactNode]] : []),
  ]
  // What isn't set here is left as it is in a post that is there, so it says nothing of it.
  const facts = found ? all.filter(([, value]) => value !== 'None' && value !== 'The site’s default') : all
  const barred = goesLive(ends) ? whyNotLive(to, filing.post_type) : ''
  // The date it already has there, when nobody has chosen another here.
  const date = filing.status === 'future' ? filing.date : there?.date ?? null
  const undated = ends === 'future' && !date
  const doing = ends === 'publish' ? 'Publish now' : ends === 'private' ? 'Publish privately' : 'Schedule'
  const where = address === null ? 'an address that is being looked up' : address ? <span className="font-medium break-words [overflow-wrap:anywhere]">{without(address)}</span> : 'an address WordPress will choose'
  // Said before anything goes live, whichever button does it.
  const goingLive = !going || barred || unchecked ? null : undated ? <p>Choose when it goes live in Publishing first.</p> : (
    <p data-testid="going-live">
      {ends === 'publish' && <>This publishes it on <span className="font-medium">{to.name}</span> at once, for anyone to see, at {where}.</>}
      {ends === 'private' && <>This publishes it on <span className="font-medium">{to.name}</span> at {where}. Only people who log in to WordPress and may see private posts will see it.</>}
      {ends === 'future' && <>WordPress will publish it on <span className="font-medium">{to.name}</span> on <span className="font-medium">{siteTime(date!, to.time_zone)}</span>, at {where}.</>}
      {address && !current.match(/^(future|publish|private)$/) && ' WordPress adds a number if another post has that address.'}
    </p>
  )
  const ready = !undated && !(looking && ahead === null)
  // What updating the one that was found leaves it as, and does at once.
  const left = found ? endsAs(wantedFor(filing.status, row?.status_chosen ?? false, found.status), standing(found.status)) : ''
  const then: Record<string, string> = { publish: ', so it goes live at once', private: ', so it is published privately at once', future: filing.date ? `, to go live on ${siteTime(filing.date, to.time_zone)}` : '' }
  const turns = found && left !== found.status ? `Its status would change from ${STATUS[found.status] ?? found.status} to ${STATUS[left] ?? left}${then[left] ?? ''}.` : ''
  const update = async () => {
    if (!found) return
    const given = { overwrite: found.version, live: goesLive(left) }
    if (asks) return press(given)
    const linked = await state.link(to.id, found)
    // Its type is the post's from here on.
    if (linked) { setSent(true); setAnswers(given); void send(to.id, { ...DEFAULTS, ...linked.settings }, given) }
  }
  const post = pressed && !busy && !failed && !asks ? there : null
  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) onOpenChange(true); else close() }}>
      <DialogContent className={found || unchecked || asks ? 'sm:max-w-xl' : 'sm:max-w-md'}>
        <DialogHeader>
          <DialogTitle>{post ? 'Sent to WordPress' : there && !anew ? 'Update in WordPress' : 'Send to WordPress'}</DialogTitle>
          <DialogDescription className="break-words">{to.name} · {without(to.address)}</DialogDescription>
        </DialogHeader>
        {post
          ? (
            <div className="grid gap-3" role="status">
              <p><span className="font-medium text-good">Sent</span>{sentAs(post, to.time_zone)}. <OpenPost href={post.edit_link}>Open in WordPress</OpenPost></p>
              {leftOut(row!.left_out).map((text) => <p key={text} className="text-muted-foreground">{text}</p>)}
              <SeoByHand page={page} fields={row!.left_out.seo ?? []} />
              {post.status === 'publish' && state.briefId && <TestOffer briefId={state.briefId} />}
              <button type="button" className={`ml-auto ${primary}`} onClick={close}>Done</button>
            </div>
          )
          : asks && !found && !unchecked ? <Choose asks={asks} said={askedOf(row!, asks)} live={live} starts={going} moved={moved} barred={barred} going={goingLive} ready={ready} busy={busy} onSend={press} onCancel={close} /> : (
            <>
              {/* Always there, so what comes into it is read out. Empty, it takes no room. */}
              <div role="status" className="empty:absolute">
                {found && (
                  <Exists
                    found={found} kind={kindOf(to, found.type)} wanted={filing.post_type} address={address ?? ''} own={own} becomes={turns}
                    replaces={seoNames(to.seo === 'no' ? [] : seo, ['title', 'text'])} barred={goesLive(left) ? whyNotLive(to, found.type) : ''}
                  />
                )}
                {unchecked && (
                  <div className={`grid ${seen ? 'gap-2.5' : 'gap-1'}`} data-testid="unchecked">
                    <p className="font-medium">{seen ? UNREAD : ASKED.unchecked}</p>
                    {seen && <Named title={seen.title} link={seen.link} />}
                    <p className="text-muted-foreground">{asks && 'Nothing was sent. '}{seen ? 'A' : 'If it is there, a'} new draft {seen ? 'may' : 'would'} be a second copy.</p>
                  </div>
                )}
                {gone && <p className="break-words" data-testid="missing">This draft came from <span className="break-all">{without(plainly(gone))}</span>. OpenOptimize couldn’t find a post at that address, so this will be sent as a new one.</p>}
              </div>
              {facts.length > 0 && (
                <dl className={`grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 ${found || unchecked ? 'border-t pt-3' : ''}`}>
                  {facts.map(([name, value]) => <div key={name} className="contents"><dt className="text-muted-foreground">{name}</dt><dd className="line-clamp-3 break-words">{value}</dd></div>)}
                </dl>
              )}
              {live && there?.link && !failed && <p>This post is live at <OpenPost href={there.link}><span className="break-all">{without(there.link)}</span></OpenPost>. Updating it changes that page at once.</p>}
              <Moves live={live} to={moved} />
              {!found && goingLive}
              {!found && !unchecked && barred && <p>{barred}</p>}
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
              <div role="status" className="empty:absolute">
                {looking && !ahead && !busy && !failed && !unchecked && <p className="text-muted-foreground">Checking what is on the site…</p>}
                {busy && sent && <p>{row?.progress || 'Saving the draft'}…</p>}
              </div>
              {failed && <p role="alert" className="rounded-[10px] bg-(--over-bg) px-3 py-2 text-(--over-fg)">{failed}</p>}
              <div className={buttons}>
                <button type="button" className="btn sm:mr-auto" disabled={busy} onClick={() => { reset(); setDismissed(false); onChange() }}>Change in Publishing</button>
                {found
                  ? <>
                    <button type="button" className={`btn ${found.by === 'source' ? '' : 'max-sm:order-1'}`} disabled={busy || adding} onClick={() => press({ as_new: true })}>Send as a new draft</button>
                    {/* It may have nothing to do with this draft, so it isn't suggested. */}
                    {found.can_update && !(goesLive(left) && whyNotLive(to, found.type)) && <button type="button" className={found.by === 'source' ? primary : 'btn'} disabled={busy || adding} onClick={() => void update()}>{found.status === 'publish' ? 'Update the live page' : `Update the ${found.type === 'page' ? 'page' : 'post'}`}</button>}
                  </>
                  : unchecked
                  ? <>
                    <button type="button" className="btn" disabled={busy || adding} onClick={() => press({ as_new: true })}>Send as a new draft</button>
                    <button type="button" className={primary} disabled={busy || adding} onClick={lookAgain}>Try again</button>
                  </>
                  : <button type="button" className={primary} disabled={busy || adding || barred !== '' || !ready} onClick={() => press(failed && sent ? answers : { live })}>{busy ? 'Sending…' : adding ? 'Adding…' : failed ? 'Try again' : going ? doing : live ? 'Update the live page' : there ? 'Update' : 'Send'}</button>}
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
  const shown = info.publications.flatMap((p) => { const to = info.connections.find((c) => c.id === p.connection); return to && (p.sending || p.error || p.asks || (p.post && !onlyLinked(p))) ? [{ ...p, to }] : [] })
  if (!shown.length && (!problem || quiet)) return null
  return (
    <div className="grid flex-none gap-1 border-b px-4 py-1.5 text-[12.5px] text-muted-foreground max-sm:px-3" role="status" data-testid="send-status">
      {shown.map((r) => (
        <div key={r.connection} className="flex flex-wrap items-center gap-x-2">
          {r.sending
            ? <span>Sending to {r.to.name} · {r.progress}</span>
            : r.asks && !r.error
              ? <>
                <span><span className="text-over">Not sent</span> to {r.to.name}. {askedOf(r, r.asks)}</span>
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
