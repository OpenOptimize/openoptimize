import { useCallback, useMemo, useState } from 'react'
import type { FoundPages, LinksData, LinksSource } from '@/lib/links'
import type { AiChoice } from '@openoptimize/scorer'
import { useParams } from 'react-router'
import { Logo } from '@/components/Shell'
import { SiteIcons } from '@/components/SiteIcon'
import { askAgain, BuildState, CHOOSING, Workbench } from '@/components/Workbench'
import { api } from '@/lib/api'
import { copyRich } from '@/lib/clipboard'
import { useFocusFrame, useFocusing, useFocusMode } from '@/lib/focus'
import { linkAddresses } from '@/lib/image-address'
import { asLines, keptText, keptWriting, linkKeeper } from '@/lib/kept-writing'
import { Centered } from '@/lib/session'
import type { JSONContent } from '@tiptap/react'
import type { DoneInfo, DraftBody, Saved, SharedBrief, UnsavedKept } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useOutsideImages } from '@/lib/useOutsideImages'

/** A link that has ended may have left writing in this browser that never reached the brief. */
function EndedLink({ token }: { token: string }) {
  const [kept] = useState(() => { const { userId, briefId } = linkKeeper(token); return keptWriting(userId, briefId) })
  const [copied, setCopied] = useState<boolean | null>(null)
  return (
    <span className="grid justify-items-center gap-3">
      This link is no longer active. Ask the person who sent it for a new one.
      {kept && (
        <>
          <span>This browser still has writing from here that was not saved.</span>
          <button className="btn" onClick={() => { const text = keptText(kept); void copyRich(asLines(text), text).then(setCopied) }}>{copied ? 'Copied' : copied === false ? 'Couldn’t copy. Try again' : 'Copy it'}</button>
        </>
      )}
    </span>
  )
}

/** What a writer sees from a shared link: one brief and its draft, nothing else. */
export function Shared() {
  const { token = '' } = useParams()
  const [every, setEvery] = useState<number | null>(2000)
  const { data: loaded, fresh, error } = useLoad(async () => {
    const shared = await api.get<SharedBrief>(`/shared/${token}`)
    setEvery(askAgain(shared.status, false))
    return { token, shared }
  }, [token], every)
  // Another link keeps the last one loaded until its own arrives; it is never shown under the new
  // link, nor when coming back to it, when a newer copy is on its way.
  const data = fresh && loaded?.token === token ? loaded.shared : null
  // Each image's address for a copy made through this link, and through no other: those it loaded
  // with, those uploaded since, and those a save says the document now shows, such as an image
  // taken out and pasted back in.
  const { known, learn } = useOutsideImages(token, data?.images)
  const save = useCallback(async (draft: DraftBody, revision: number) => {
    const saved = await api.put<Saved>(`/shared/${token}/draft`, { ...draft, revision })
    learn(saved.images)
    return saved
  }, [token, learn])
  const keepUnsaved = useCallback((draft: DraftBody, revision: number) => api.post<UnsavedKept>(`/shared/${token}/draft/unsaved`, { ...draft, revision }), [token])
  const keepAs = useMemo(() => linkKeeper(token), [token])
  const saveWriterBrief = useCallback(async (doc: JSONContent, revision: number) => {
    const saved = await api.put<{ revision: number; images?: Record<string, string> | null }>(`/shared/${token}/writer-brief`, { doc, revision })
    learn(saved.images)
    return saved
  }, [token, learn])
  const chooseFacts = useCallback((facts: string[], choice: AiChoice | null) => api.put<{ facts_ticked: string[]; facts_missing: string[] }>(`/shared/${token}/draft/facts/choice`, { facts, choice }), [token])
  const ignoreFacts = useCallback((facts: string[], ignored: boolean) => api.put<{ facts_ignored: string[] }>(`/shared/${token}/draft/facts/ignored`, { facts, ignored }), [token])
  const linkPages = useMemo<LinksSource>(() => ({
    load: () => api.get<LinksData>(`/shared/${token}/link-targets`),
    skip: (address, skipped) => api.put<{ skipped: string[] }>(`/shared/${token}/draft/links-skipped`, { address, skipped }),
    find: (words, any) => api.get<FoundPages>(`/shared/${token}/link-pages?q=${encodeURIComponent(words)}${any ? '&any_word=true' : ''}`),
  }), [token])
  const setDone = useCallback((done: boolean, revision?: number) => api.put<{ done: DoneInfo | null }>(`/shared/${token}/done`, { done, revision }), [token])
  const maxUpload = data?.max_upload_bytes
  // A link that can write can add images to this brief, and to no other.
  const upload = useMemo(() => (maxUpload ? {
    send: async (file: File) => {
      const made = await api.upload<{ id: string; url: string; outside: string }>(`/shared/${token}/uploads`, file)
      learn({ [made.id]: made.outside })
      return made.url
    },
    maxBytes: maxUpload,
  } : undefined), [token, maxUpload, learn])
  // Images load through the link. A copy carries an address made for this link, with no token, so it stops when the link is revoked.
  const addresses = useMemo(() => linkAddresses(window.location.origin, token, known), [token, known])
  // In focus mode the link's header steps back too, as the app bar does.
  const focusing = useFocusing()
  const [focusRemembered] = useFocusMode()
  useFocusFrame(focusRemembered && !data && !error)

  return (
    <div className="flex h-full flex-col text-[13.5px]">
      {!focusing && (
        <header data-frame className="flex h-[52px] flex-none items-center gap-3 px-5">
          <Logo />
          <span className="rounded-full border px-2.5 text-[12px] leading-[22px] text-muted-foreground">Shared brief</span>
        </header>
      )}
      <main data-frame-main className={`min-h-0 flex-1 ${focusing ? 'p-2' : 'px-2 pb-2'}`}>
        {error && !data ? <div className="card h-full"><Centered>{error.status === 404 ? <EndedLink token={token} /> : error.message}</Centered></div>
          : !data ? <div className="card h-full"><Centered>Loading…</Centered></div>
          : data.status !== 'ready' || !data.data ? <BuildState keyword={data.keyword} status={data.status} progress={data.status === 'choosing' ? CHOOSING : data.progress} error="This brief is not ready. Ask the person who sent it to check it." />
          : <SiteIcons key={token} from={`/shared/${token}/site-icons`}><Workbench brief={data.data} keyword={data.keyword} target={data.target} draft={data.draft} canEdit={data.can_edit} save={save} keepUnsaved={keepUnsaved} keepAs={keepAs} upload={upload} addresses={addresses} writerBrief={{ ...data.writer_brief, canEdit: data.can_edit && data.can_edit_brief, save: saveWriterBrief, readAs: token.slice(0, 8) }} chooseFacts={chooseFacts} ignoreFacts={ignoreFacts} linkPages={linkPages} ai={{ weights: data.ai_weights, pages: data.ai_pages }} done={data.can_edit ? { set: setDone } : undefined} /></SiteIcons>}
      </main>
    </div>
  )
}
