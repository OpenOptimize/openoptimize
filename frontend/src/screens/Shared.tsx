import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useParams } from 'react-router'
import { Logo } from '@/components/Shell'
import { BuildState, Workbench } from '@/components/Workbench'
import { api } from '@/lib/api'
import { linkAddresses } from '@/lib/image-address'
import { Centered } from '@/lib/session'
import type { JSONContent } from '@tiptap/react'
import type { DraftBody, Saved, SharedBrief } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

/** What a writer sees from a shared link: one brief and its draft, nothing else. */
export function Shared() {
  const { token = '' } = useParams()
  const [waiting, setWaiting] = useState(true)
  const { data: loaded, fresh, error } = useLoad(async () => {
    const shared = await api.get<SharedBrief>(`/shared/${token}`)
    setWaiting(shared.status === 'queued' || shared.status === 'building')
    return { token, shared }
  }, [token], waiting ? 2000 : null)
  // Another link keeps the last one loaded until its own arrives; it is never shown under the new
  // link, nor when coming back to it, when a newer copy is on its way.
  const data = fresh && loaded?.token === token ? loaded.shared : null
  const save = useCallback((draft: DraftBody, revision: number) => api.put<Saved>(`/shared/${token}/draft`, { ...draft, revision }), [token])
  const saveWriterBrief = useCallback((doc: JSONContent, revision: number) => api.put<{ revision: number }>(`/shared/${token}/writer-brief`, { doc, revision }), [token])
  const maxUpload = data?.max_upload_bytes
  // A link that can write can add images to this brief, and to no other.
  // Each image's address for a copy made through this link: the brief's own, and any uploaded since it loaded.
  const known = useRef<Record<string, string>>({})
  const sent = useRef<Record<string, string>>({})
  const images = data?.images
  useEffect(() => { if (images) known.current = images }, [images])
  const upload = useMemo(() => (maxUpload ? {
    send: async (file: File) => {
      const made = await api.upload<{ id: string; url: string; outside: string }>(`/shared/${token}/uploads`, file)
      sent.current = { ...sent.current, [made.id]: made.outside }
      return made.url
    },
    maxBytes: maxUpload,
  } : undefined), [token, maxUpload])
  // Images load through the link. A copy carries an address made for this link, with no token, so it stops when the link is revoked.
  const addresses = useMemo(() => linkAddresses(window.location.origin, token, () => ({ ...known.current, ...sent.current })), [token])

  return (
    <div className="flex h-full flex-col text-[13.5px]">
      <header className="flex h-[52px] flex-none items-center gap-3 px-5">
        <Logo />
        <span className="rounded-full border px-2.5 text-[12px] leading-[22px] text-muted-foreground">Shared brief</span>
      </header>
      <main className="min-h-0 flex-1 px-2 pb-2">
        {error && !data ? <div className="card h-full"><Centered>{error.status === 404 ? 'This link is no longer active. Ask the person who sent it for a new one.' : error.message}</Centered></div>
          : !data ? <div className="card h-full"><Centered>Loading…</Centered></div>
          : data.status !== 'ready' || !data.data ? <BuildState keyword={data.keyword} status={data.status} progress="" error="This brief is not ready. Ask the person who sent it to check it." />
          : <Workbench key={token} brief={data.data} keyword={data.keyword} target={data.target} draft={data.draft} canEdit={data.can_edit} save={save} upload={upload} addresses={addresses} writerBrief={{ ...data.writer_brief, canEdit: data.can_edit && data.can_edit_brief, save: saveWriterBrief }} />}
      </main>
    </div>
  )
}
