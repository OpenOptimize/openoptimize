import { useState } from 'react'
import { ExternalLink, Send as SendIcon } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api, ApiError } from '@/lib/api'
import type { LeftOut, Publication, SendChoice, SendingInfo } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const NOTHING: SendingInfo = { connections: [], publications: [] }
const POLL_MS = 1500
const STATUS: Record<string, string> = { draft: 'as a draft', pending: 'as pending review', publish: 'as published', private: 'as private', future: 'as scheduled' }

/** Sending this draft to WordPress. `briefId` is set only where this person may. `settle` saves what
 *  is written and answers whether it is saved, so what is sent is what is on the screen. */
export function useSend(briefId: string | undefined, settle: () => Promise<boolean>) {
  const [polling, setPolling] = useState(false)
  const { data, reload } = useLoad(async () => {
    if (!briefId) return NOTHING
    const got = await api.get<SendingInfo>(`/publishing/briefs/${briefId}`)
    // A server older than this page answers with something else, and has nowhere to send to.
    if (!Array.isArray(got?.connections) || !Array.isArray(got.publications)) return NOTHING
    setPolling(got.publications.some((p) => p.sending))
    return got
  }, [briefId], polling ? POLL_MS : null)
  const [starting, setStarting] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const { connections, publications } = data ?? NOTHING

  const send = async (connection: string) => {
    if (starting || !briefId) return
    setStarting(true)
    setProblem(null)
    try {
      if (!(await settle())) {
        setProblem('Your changes are not saved yet, so nothing was sent. Try again once they are.')
        return
      }
      await api.post<Publication>(`/publishing/briefs/${briefId}/send`, { connection })
      setPolling(true)
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Could not send that. Try again.')
    } finally {
      await reload()
      setStarting(false)
    }
  }
  const sent = new Set(publications.filter((p) => p.post).map((p) => p.connection))
  return {
    /** Where it has not gone yet. */
    choices: connections.filter((c) => !sent.has(c.id)),
    rows: publications.flatMap((p) => { const to = connections.find((c) => c.id === p.connection); return to ? [{ ...p, to }] : [] }),
    busy: starting || publications.some((p) => p.sending),
    problem,
    send,
  }
}

type State = ReturnType<typeof useSend>

export function SendButton({ state }: { state: State }) {
  const { choices, busy, send } = state
  const [open, setOpen] = useState(false)
  if (!choices.length) return null
  const look = 'flex h-8 flex-none items-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 text-[13px] max-sm:px-2 font-medium hover:bg-accent disabled:opacity-60'
  const inside = <><SendIcon className="size-3.5" aria-hidden /><span className="max-xl:sr-only">Send to WordPress</span></>
  if (choices.length === 1) {
    return <button type="button" className={look} disabled={busy} title={`Send to ${choices[0].name}`} onClick={() => void send(choices[0].id)}>{inside}</button>
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" className={look} disabled={busy} title="Send to WordPress" />}>{inside}</PopoverTrigger>
      <PopoverContent align="end" className="w-64 gap-1 p-1.5 text-[13.5px]">
        {choices.map((c: SendChoice) => (
          <button key={c.id} type="button" className="nav-item" onClick={() => { setOpen(false); void send(c.id) }}><span className="min-w-0 truncate">{c.name}</span></button>
        ))}
      </PopoverContent>
    </Popover>
  )
}

/** What did not go with the post, in words. */
export function leftOut(what: LeftOut): string[] {
  const seo = what.seo ?? []
  const fields = seo.length === 2 ? 'SEO title and meta description' : seo[0] === 'title' ? 'SEO title' : 'meta description'
  return [
    ...(what.older
      ? ['An earlier try had reached WordPress after all. The post is the draft as it was then, without the changes made since.']
      : what.adopted ? ['The post was already in WordPress, so nothing was sent this time. Look it over there.'] : []),
    ...(seo.length && what.adopted ? [`The ${fields} in WordPress may not match. Check ${seo.length === 2 ? 'them' : 'it'} there.`] : []),
    ...(seo.length && !what.adopted ? [`The site did not keep the ${fields}. Add ${seo.length === 2 ? 'them' : 'it'} in WordPress.`] : []),
    ...(what.seo_unconfirmed ? ['The SEO title and meta description were sent, but this site can’t confirm them. Check them in WordPress.'] : []),
    ...(what.featured ? ['The featured image is on another website, so it was not set.'] : []),
    ...(what.unchecked ? ['The post could not be checked after it was sent. Look it over in WordPress.'] : []),
  ]
}

/** How each send stands, in a row under the header. */
export function SendNote({ state }: { state: State }) {
  const { rows, problem, send, busy } = state
  const shown = rows.filter((r) => r.sending || r.error || r.post)
  if (!shown.length && !problem) return null
  return (
    <div className="grid flex-none gap-1 border-b px-4 py-1.5 text-[12.5px] text-muted-foreground max-sm:px-3" role="status" data-testid="send-status">
      {shown.map((r) => (
        <div key={r.connection} className="flex flex-wrap items-center gap-x-2">
          {r.sending
            ? <span>Sending to {r.to.name} · {r.progress}</span>
            : r.post
              ? <>
                <span><span className="font-medium text-good">Sent</span> to {r.to.name} {STATUS[r.post.status] ?? ''}</span>
                <a className="inline-flex items-center gap-1 font-medium text-foreground underline underline-offset-2" href={r.post.edit_link} target="_blank" rel="noreferrer">Open in WordPress<ExternalLink className="size-3" aria-hidden /></a>
                {leftOut(r.left_out).map((text) => <span key={text} className="basis-full">{text}</span>)}
              </>
              : <>
                <span className="text-over">Not sent to {r.to.name}. {r.error}</span>
                <button type="button" className="font-medium text-foreground underline underline-offset-2 disabled:opacity-60" disabled={busy} onClick={() => void send(r.connection)}>Try again</button>
              </>}
        </div>
      ))}
      {problem && <span className="text-over" role="alert">{problem}</span>}
    </div>
  )
}
