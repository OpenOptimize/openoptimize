import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from './api'
import type { Asks, Filing, LeftOut, ListedPost, Publication, SendAnswers, SendChoice, SendingInfo, SeoField, SiteTerm } from './types'
import { siteTime } from './publish'
import { useLoad } from './useLoad'

const NOTHING: SendingInfo = { can_send: false, chosen: null, connections: [], publications: [], seen: [] }
const POLL_MS = 1500
export const DEFAULTS: Filing = { post_type: 'post', status: 'draft', date: null, categories: [], tags: [] }

/** A post's status in WordPress's words, and in the middle of a sentence. */
export const STATUS: Record<string, string> = { draft: 'Draft', pending: 'Pending review', publish: 'Published', private: 'Private', future: 'Scheduled', trash: 'In the Trash', deleted: 'Deleted' }
export const AS: Record<string, string> = { draft: 'as a draft', pending: 'for review', publish: 'as published', private: 'as private', future: 'as scheduled' }

/** What a post was sent as, to follow "Sent", with its time if it is scheduled. */
export const sentAs = (post: { status: string; date: string | null }, zone: string) => (post.status === 'future' && post.date ? `, scheduled for ${siteTime(post.date, zone)}` : AS[post.status] ? ` ${AS[post.status]}` : '')

/** Why it stopped, as a sentence. */
export const ASKED: Record<Asks['why'], string> = {
  changed: 'The post was changed in WordPress after it was last sent.',
  unsure: 'An answer from WordPress was lost, so the post there may have been changed since.',
  trashed: 'The post is in the Trash in WordPress.',
  deleted: 'The post is no longer in WordPress.',
  live: 'The post is live now.',
  exists: 'A post this draft may be meant for is already there.',
  unchecked: 'OpenOptimize couldn’t check whether this is already in WordPress.',
}

export const UNREAD = 'OpenOptimize found this in WordPress but couldn’t read it.'

/** Linked to a post that was there already, and nothing has been sent to it yet. */
export const onlyLinked = (row: Publication) => Boolean(row.post?.linked && !row.sent_at)

/** The same for a send of this draft's, which may be the first to a post that was there already. */
export const askedOf = (row: Publication, asks: Asks) => (
  asks.why === 'unsure' && onlyLinked(row) ? 'This is the first update of a post that was already there.'
    : asks.why === 'live' && row.post?.status === 'private' ? 'Updating it would change its address.'
    : asks.why === 'unchecked' && asks.seen ? UNREAD : ASKED[asks.why]
)

const words = (e: unknown, otherwise: string) => (e instanceof ApiError ? e.message : otherwise)

/** A brief's WordPress section: where its draft goes, how it is filed there, and sending it.
 *  `briefId` is set only for people who may see the section. `settle` saves what is written and
 *  answers which revision that is, or null if it isn't saved, so what is sent is what is on the screen. */
export function useSend(briefId: string | undefined, settle: () => Promise<number | null>) {
  const [polling, setPolling] = useState(false)
  const { data, reload, set } = useLoad(async () => {
    if (!briefId) return NOTHING
    const got = await api.get<SendingInfo>(`/publishing/briefs/${briefId}`)
    // A server older than this page answers with something else, and has nowhere to send to.
    if (!Array.isArray(got?.connections) || !Array.isArray(got.publications) || !Array.isArray(got.seen)) return NOTHING
    return got
  }, [briefId], polling ? POLL_MS : null)
  const info = data ?? NOTHING
  // Until it has loaded, no publications means only that nobody has looked.
  const known = Boolean(briefId) && data !== null
  const sending = info.publications.some((p) => p.sending)
  useEffect(() => setPolling(sending), [sending])
  const latest = useRef(info)
  latest.current = info
  const [picked, setPicked] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  // What was chosen here and is not yet kept by the server, over what it last said.
  const [ahead, setAhead] = useState<{ connection: string; filing: Partial<Filing> } | null>(null)
  // One change at a time, in the order they were made, so an older answer never lands on a newer one.
  const queue = useRef<Promise<void>>(Promise.resolve())
  const waiting = useRef(0)
  // Whether one of those waiting could not be kept.
  const lost = useRef(false)

  const to = info.connections.find((c) => c.id === (picked ?? info.chosen)) ?? info.connections[0] ?? null
  const row = info.publications.find((p) => p.connection === to?.id) ?? null
  const filing: Filing = { ...DEFAULTS, ...row?.settings, ...(ahead && ahead.connection === to?.id ? ahead.filing : {}) }

  /** Show a publication as the server has just answered it. */
  const place = (row: Publication, more: Partial<SendingInfo> = {}) => {
    const was = latest.current
    set({ ...was, ...more, publications: [...was.publications.filter((p) => p.connection !== row.connection), row] })
  }

  const keep = (connection: string, filing: Partial<Filing>) => {
    if (!briefId) return
    setPicked(connection)
    setProblem(null)
    setAhead((a) => ({ connection, filing: { ...(a?.connection === connection ? a.filing : {}), ...filing } }))
    if (!waiting.current) lost.current = false
    waiting.current += 1
    queue.current = queue.current.then(async () => {
      try {
        const kept = await api.put<Publication>(`/publishing/briefs/${briefId}/settings`, { connection, ...filing })
        place(kept, { chosen: connection })
      } catch (e) {
        lost.current = true
        setProblem(words(e, 'Could not keep that choice. Try again.'))
        // It may have been refused for something this page has not heard of, such as a send.
        void reload()
      } finally {
        waiting.current -= 1
        if (!waiting.current) setAhead(null)
      }
    })
  }

  // As they are now, for an answer that comes later.
  const now = useRef({ to, filing })
  now.current = { to, filing }
  const [adding, setAdding] = useState(false)
  /** Make a category or tag in WordPress and choose it. It continues if the pane is closed, and
   *  nothing can be sent until it is there to be seen. */
  const add = async (site: SendChoice, kind: 'categories' | 'tags', name: string) => {
    setAdding(true)
    setProblem(null)
    try {
      const made = await api.post<SiteTerm>(`/publishing/connections/${site.id}/terms`, { kind, name })
      if (now.current.to?.id !== site.id) return setProblem(`“${made.name}” was added to ${site.name}, but is not chosen for this draft.`)
      const chosen = now.current.filing[kind]
      if (!chosen.some((t) => t.id === made.id)) keep(site.id, { [kind]: [...chosen, made] })
    } catch (e) {
      setProblem(`“${name}” was not added. ${words(e, 'Try again.')}`)
    } finally {
      setAdding(false)
    }
  }

  const send = async (connection: string, shown?: Filing, answers: SendAnswers = {}) => {
    if (starting || !briefId) return
    setStarting(true)
    setProblem(null)
    try {
      // Choices still on their way go first. If one can't be kept, nothing is sent.
      if (waiting.current) {
        while (waiting.current) await queue.current
        if (lost.current) {
          setProblem('A choice could not be kept, so nothing was sent. Check the choices, then send.')
          return
        }
      }
      const revision = await settle()
      if (revision === null) {
        setProblem('Your changes are not saved yet, so nothing was sent. Try again once they are.')
        return
      }
      // Its answer says it is being sent, which is what starts following it.
      place(await api.post<Publication>(`/publishing/briefs/${briefId}/send`, { connection, shown, revision, ...answers }))
    } catch (e) {
      setProblem(words(e, 'Could not send that. Try again.'))
    } finally {
      await reload()
      setStarting(false)
    }
  }

  const [linking, setLinking] = useState(false)
  const relink = async (ask: () => Promise<Publication>, otherwise: string) => {
    setLinking(true)
    setProblem(null)
    try {
      const row = await ask()
      place(row, { chosen: row.connection })
      return row
    } catch (e) {
      setProblem(words(e, otherwise))
      return null
    } finally {
      setLinking(false)
    }
  }
  const at = (connection: string) => `/publishing/briefs/${briefId}/connections/${connection}/link`
  /** Have the draft update a post that is there already. Nothing is written in WordPress. */
  const link = (connection: string, post: Pick<ListedPost, 'id' | 'type'>) => relink(() => api.put<Publication>(at(connection), { type: post.type, id: post.id }), 'Could not link that post. Try again.')
  const unlink = (connection: string) => relink(() => api.delete<Publication>(at(connection)), 'Could not unlink it. Try again.')

  return {
    briefId,
    info,
    known,
    link,
    unlink,
    /** The connection the section shows, how it is filed there, and how its send stands. */
    to,
    row,
    filing,
    keep,
    add,
    adding,
    /** Show another connection, without choosing it for good. */
    pick: setPicked,
    send,
    busy: starting || sending || linking,
    problem,
    clear: () => setProblem(null),
  }
}
export type SendState = ReturnType<typeof useSend>

const SEO_NAMES: Record<SeoField, string> = { title: 'SEO title', description: 'meta description', social_title: 'social title', social_description: 'social description', social_image: 'social image' }

/** The fields an SEO plugin takes, as they are called on the screen: "SEO title and meta description".
 *  `first` are others to name before them. */
export function seoNames(fields: SeoField[], first: string[] = []): string {
  const names = [...first, ...fields.map((f) => SEO_NAMES[f])]
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0] ?? ''
}

/** What did not go with the post, in words. */
export function leftOut(what: LeftOut): string[] {
  const seo = what.seo ?? []
  const still = what.seo_still ?? []
  const fields = seoNames(seo)
  return [
    ...(what.raced ? ['Someone changed the post in WordPress at the same moment. Their version is among the post’s revisions there.'] : []),
    ...(what.older
      ? ['An earlier try had reached WordPress after all. The post is the draft as it was then, without the changes made since.']
      : what.adopted ? ['The post was already in WordPress, so nothing was sent this time. Look it over there.'] : []),
    ...(seo.length && what.seo_nowhere ? [`This site has no SEO plugin that takes the ${fields}, so ${seo.length > 1 ? 'they were' : 'it was'} not sent.`] : []),
    ...(seo.length && !what.seo_nowhere && (what.adopted || what.recovered) ? [`The ${fields} in WordPress may not match. Check ${seo.length > 1 ? 'them' : 'it'} there.`] : []),
    ...(seo.length && !what.seo_nowhere && !what.adopted && !what.recovered ? [`The site did not keep the ${fields}. Add ${seo.length > 1 ? 'them' : 'it'} in WordPress.`] : []),
    ...(still.length ? [`The ${seoNames(still)} may still be filled in there. Empty ${still.length > 1 ? 'them' : 'it'} in WordPress.`] : []),
    ...(what.seo_unconfirmed ? ['The SEO fields were sent, but this site can’t confirm them. Check them in WordPress.'] : []),
    ...(what.featured ? ['The featured image is on another website, so it was not set.'] : []),
    ...(what.unchecked ? ['The post could not be checked after it was sent. Look it over in WordPress.'] : []),
  ]
}
