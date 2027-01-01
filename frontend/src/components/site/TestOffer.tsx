// After a live page is updated from here: whether to measure what that does (decision 0173).
import { useState } from 'react'
import { Link } from 'react-router'
import { api, ApiError } from '@/lib/api'
import { LENGTH } from '@/lib/seo-tests'
import { daysName } from '@/lib/sites'
import type { SeoTest, SeoTestOffer } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

export function TestOffer({ briefId }: { briefId: string }) {
  const { data } = useLoad(() => api.get<SeoTestOffer | null>(`/briefs/${briefId}/seo-test-offer`), [briefId])
  const [started, setStarted] = useState<SeoTest | null>(null)
  const [busy, setBusy] = useState(false)
  const [wrong, setWrong] = useState('')
  if (!data) return null
  const start = async () => {
    setBusy(true)
    setWrong('')
    try {
      const name = `Updated ${data.page.title || new URL(data.page.address).pathname}`.slice(0, 120)
      setStarted(await api.post<SeoTest>(`/sites/${data.site}/seo-tests`, { name, weeks: LENGTH, send: data.send }))
    } catch (e) {
      setWrong(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  if (started) return <p className="border-t pt-3" role="status">SEO test started. It needs figures up to {daysName(started.ready, started.ready)}. <Link to={`/sites/${data.site}/changes?${new URLSearchParams({ kind: 'test', open: started.id })}`} className="font-medium underline underline-offset-2">See the test</Link></p>
  return (
    <div className="grid gap-2 border-t pt-3">
      <p className="text-muted-foreground">See what this update does to clicks, compared with similar pages that didn’t change. It takes {LENGTH} weeks.</p>
      {wrong && <p role="alert" className="text-over">{wrong}</p>}
      <button type="button" className="btn justify-self-start" disabled={busy} onClick={() => void start()}>Start SEO test</button>
    </div>
  )
}
