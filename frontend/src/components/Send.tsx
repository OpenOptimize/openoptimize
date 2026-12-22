import { useState, type ReactNode } from 'react'
import type { JSONContent } from '@tiptap/react'
import type { PageMeta } from '@openoptimize/scorer'
import { Check, Copy, ExternalLink, Send as SendIcon, TriangleAlert } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { ImageAddresses } from '@/lib/image-address'
import { draftImages, featuredOf, type Properties } from '@/lib/properties'
import { AS, DEFAULTS, leftOut, STATUS, type SendState } from '@/lib/sending'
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
  if (!state.info.can_send || !state.to || state.row?.post) return null
  return (
    <button type="button" disabled={state.busy} title="Send to WordPress" onClick={() => { state.clear(); onOpen() }}
      className="flex h-8 flex-none items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 text-[13px] font-medium hover:bg-accent disabled:opacity-60 max-sm:px-2">
      <SendIcon className="size-3.5" aria-hidden /><span className="max-xl:sr-only">Send to WordPress</span>
    </button>
  )
}

/** The SEO fields the site can't take, or did not keep, to paste in by hand. */
function SeoByHand({ meta, fields }: { meta: PageMeta; fields: ('title' | 'description')[] }) {
  const shown = fields.filter((f) => meta[f].trim())
  if (!shown.length) return null
  return (
    <div className="flex flex-wrap gap-2">
      {shown.map((f) => <CopyText key={f} text={meta[f].trim()} what={f === 'title' ? 'SEO title' : 'meta description'} />)}
    </div>
  )
}

/** The confirm step: what will be sent, as the Properties pane and the draft hold it. No fields of its own. */
export function SendDialog({ state, page, open, onOpenChange, onChange }: { state: SendState; page: SendPage; open: boolean; onOpenChange: (open: boolean) => void; onChange: () => void }) {
  const { to, row, filing, busy, adding, problem, send } = state
  // Whether Send was pressed since it opened, so a failure from before is not shown as this one's.
  const [sent, setSent] = useState(false)
  if (!to) return null
  const type = to.post_types.find((t) => t.type === filing.post_type)
  const takes = (taxonomy: string) => type?.taxonomies.includes(taxonomy) ?? false
  const own = savedSlug(page.slug)
  const featured = featuredOf(page.props, page.doc, page.addresses)
  const outside = new Set(draftImages(page.doc).filter((i) => i.id === null).map((i) => i.src)).size
  const excerpt = page.props.excerpt.trim() || (to.description_as_excerpt ? page.meta.description.trim() : '')
  const hasSeo = Boolean(page.meta.title.trim() || page.meta.description.trim())
  const warnings = [
    ...(own ? [] : [`There is no slug, so the keyword’s is used: ${slugOf(page.keyword) || 'WordPress will make one'}.`]),
    ...(featured ? [] : ['There is no featured image.']),
    ...(featured && !featured.own ? ['The featured image is on another website, so it won’t be set.'] : []),
    ...(outside ? [`${outside === 1 ? 'One image is' : `${outside} images are`} from other websites and will stay there.`] : []),
    ...(to.seo === 'unconfirmed' && hasSeo ? ['This site can’t confirm the SEO title and meta description, so check them after sending.'] : []),
  ]
  const facts: [string, ReactNode][] = [
    ['Type', type?.name ?? filing.post_type],
    ['Status', STATUS[filing.status] ?? filing.status],
    ...(takes('category') ? [['Categories', filing.categories.map((c) => c.name).join(', ') || 'The site’s default'] as [string, ReactNode]] : []),
    ...(takes('post_tag') ? [['Tags', filing.tags.map((c) => c.name).join(', ') || 'None'] as [string, ReactNode]] : []),
    ['Slug', <span className="break-all">{own || slugOf(page.keyword) || 'Made by WordPress'}</span>],
    ['Featured image', featured ? <img src={featured.shown} alt={featured.alt || 'Featured image'} className="h-14 rounded-lg object-cover shadow-[inset_0_0_0_1px_var(--border)]" /> : 'None'],
    ['Excerpt', excerpt || 'None'],
  ]
  const post = sent ? row?.post : null
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) setSent(false); onOpenChange(next) }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{post ? 'Sent to WordPress' : 'Send to WordPress'}</DialogTitle>
          <DialogDescription className="break-words">{to.name} · {to.address.replace(/^https?:\/\//, '').replace(/\/$/, '')}</DialogDescription>
        </DialogHeader>
        {post
          ? (
            <div className="grid gap-3" role="status">
              <p><span className="font-medium text-good">Sent</span> {AS[post.status] ?? ''}. <OpenPost href={post.edit_link}>Open in WordPress</OpenPost></p>
              {leftOut(row!.left_out).map((text) => <p key={text} className="text-muted-foreground">{text}</p>)}
              <SeoByHand meta={page.meta} fields={row!.left_out.seo ?? []} />
              <button type="button" className={`ml-auto ${primary}`} onClick={() => { setSent(false); onOpenChange(false) }}>Done</button>
            </div>
          )
          : (
            <>
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2">
                {facts.map(([name, value]) => <div key={name} className="contents"><dt className="text-muted-foreground">{name}</dt><dd className="line-clamp-3 break-words">{value}</dd></div>)}
              </dl>
              {warnings.length > 0 && (
                <ul className="grid gap-1.5 text-[13px] text-muted-foreground" aria-label="Before you send">
                  {warnings.map((text) => <li key={text} className="flex gap-2"><TriangleAlert className="mt-0.5 size-3.5 flex-none text-warn" aria-hidden /><span className="min-w-0 break-words">{text}</span></li>)}
                </ul>
              )}
              {to.seo === 'no' && hasSeo && (
                <div className="grid gap-2">
                  <p className="text-[13px] text-muted-foreground">This site has no SEO plugin that takes the SEO title and meta description. Copy them across by hand.</p>
                  <SeoByHand meta={page.meta} fields={['title', 'description']} />
                </div>
              )}
              {busy && sent && <p role="status">{row?.progress || 'Saving the draft'}…</p>}
              {!busy && (problem || (sent && row?.error)) && <p role="alert" className="rounded-[10px] bg-(--over-bg) px-3 py-2 text-(--over-fg)">{problem || row?.error}</p>}
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" className="btn" disabled={busy} onClick={() => { setSent(false); onChange() }}>Change in Properties</button>
                <button type="button" className={`ml-auto ${primary}`} disabled={busy || adding} onClick={() => { setSent(true); void send(to.id, filing) }}>{busy ? 'Sending…' : adding ? 'Adding…' : sent ? 'Try again' : 'Send'}</button>
              </div>
            </>
          )}
      </DialogContent>
    </Dialog>
  )
}

/** How each send stands, in a row under the header. */
export function SendNote({ state, quiet }: { state: SendState; quiet: boolean }) {
  const { info, problem, send, busy, adding } = state
  const shown = info.publications.flatMap((p) => { const to = info.connections.find((c) => c.id === p.connection); return to && (p.sending || p.error || p.post) ? [{ ...p, to }] : [] })
  if (!shown.length && (!problem || quiet)) return null
  return (
    <div className="grid flex-none gap-1 border-b px-4 py-1.5 text-[12.5px] text-muted-foreground max-sm:px-3" role="status" data-testid="send-status">
      {shown.map((r) => (
        <div key={r.connection} className="flex flex-wrap items-center gap-x-2">
          {r.sending
            ? <span>Sending to {r.to.name} · {r.progress}</span>
            : r.post
              ? <>
                <span><span className="font-medium text-good">Sent</span> to {r.to.name} {AS[r.post.status] ?? ''}</span>
                <OpenPost href={r.post.edit_link}>Open in WordPress</OpenPost>
                {leftOut(r.left_out).map((text) => <span key={text} className="basis-full">{text}</span>)}
              </>
              : <>
                <span className="text-over">Not sent to {r.to.name}. {r.error}</span>
                <button type="button" className="font-medium text-foreground underline underline-offset-2 disabled:opacity-60" disabled={busy || adding} onClick={() => void send(r.connection, { ...DEFAULTS, ...r.settings })}>Try again</button>
              </>}
        </div>
      ))}
      {/* While the dialog is open it says this itself. */}
      {problem && !quiet && <span className="text-over" role="alert">{problem}</span>}
    </div>
  )
}
