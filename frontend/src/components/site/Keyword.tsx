// A page's target keyword: what it is, and choosing another.
import { useState, type FormEvent } from 'react'
import { Check, ChevronDown } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import { useCan } from '@/lib/session'
import { count, shown } from '@/lib/sites'
import type { Site, SitePageDetail, SitePageRow, SiteSearch } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'

const OFFERED = 6

export function Keyword({ row, title, pick }: { row: SitePageRow; title: string; pick: () => void }) {
  const can = useCan()
  const chosen = row.keyword_source === 'chosen'
  const words = (
    <>
      <span className="truncate">{row.keyword || (can('change') ? 'Add keyword' : '–')}</span>
      {chosen && <span title="Chosen by a person" className="flex-none"><Check aria-hidden className="size-3.5 text-muted-foreground" /></span>}
    </>
  )
  return (
    <span className="block min-w-0">
      {can('change') ? (
        <button
          type="button"
          onClick={pick}
          title={row.keyword || undefined}
          aria-label={row.keyword ? `Change target keyword for ${title}: ${row.keyword}${chosen ? ', chosen by a person' : ''}` : `Add a target keyword for ${title}`}
          className={`-ml-2 flex min-h-7 max-w-full items-center gap-1 rounded-md px-2 text-left hover:bg-accent max-sm:min-h-10 ${row.keyword ? '' : 'text-muted-foreground'}`}
        >
          {words}{row.keyword && <ChevronDown aria-hidden className="size-3.5 flex-none text-muted-foreground" />}
        </button>
      ) : <span className="flex min-h-7 items-center gap-1" title={row.keyword || undefined}>{words}</span>}
      {row.keyword_shared && <span className="block text-[12px] text-over">Used on another page</span>}
      {row.keyword_better && <span className="block truncate text-[12px] text-muted-foreground" title={row.keyword_better}>More clicks: {row.keyword_better}</span>}
    </span>
  )
}

export function KeywordDialog({ site, row, title, search, close, saved }: { site: Site; row: SitePageRow; title: string; search: SiteSearch | null; close: () => void; saved: () => void }) {
  const has = !!search?.period && !!row.now?.impressions
  const { data, loading } = useLoad(() => (has ? api.get<SitePageDetail>(`/sites/${site.id}/pages/${row.id}?range=${search!.range}`) : Promise.resolve(null)), [site.id, row.id])
  const [picked, setPicked] = useState(row.keyword)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const all = data?.searches ?? []
  const now = row.keyword.toLowerCase()
  // The one it has and the better one are always among them, however few clicks they have on these dates.
  const list: { query: string; clicks?: number; position?: number | null }[] = [
    ...(row.keyword && !loading && !all.some((s) => s.query === now) ? [{ query: row.keyword }] : []),
    ...all.filter((s, n) => n < OFFERED || s.query === row.keyword_better || s.query === now),
  ]
  const keyword = text.trim() || picked

  const save = async (next: string) => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await api.put(`/sites/${site.id}/pages/${row.id}/keyword`, { keyword: next })
      saved()
      close()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Couldn’t save the keyword. Try again.')
      setBusy(false)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (keyword) void save(keyword)
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] gap-4 overflow-y-auto p-5 text-[13.5px] sm:max-w-[520px]">
        <form onSubmit={submit} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">Target keyword</DialogTitle>
            <DialogDescription className="wrap-anywhere">{title}</DialogDescription>
          </DialogHeader>
          {has && loading && <p className="text-muted-foreground">Loading…</p>}
          {list.length > 0 && has && (
            <table className="ev-table mt-0!">
              <thead><tr><th scope="col">Query</th><th scope="col" className="n">Clicks</th><th scope="col" className="n">Position</th></tr></thead>
              <tbody>
                {list.map((s) => (
                  <tr key={s.query}>
                    <td><label className="flex min-h-7 cursor-pointer items-center gap-2.5 wrap-anywhere max-sm:min-h-10"><input type="radio" name="keyword" className="size-4 flex-none accent-(--brand)" checked={!text.trim() && picked.toLowerCase() === s.query.toLowerCase()} onChange={() => { setPicked(s.query); setText('') }} />{s.query}</label></td>
                    <td className="n align-middle!">{s.clicks === undefined ? '–' : count(s.clicks)}</td>
                    <td className="n align-middle!">{shown(s.position ?? null, 'position')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <input aria-label="Type a keyword" placeholder={list.length && has ? 'Or type your own' : row.keyword || 'Type a keyword'} value={text} maxLength={120} disabled={busy} autoFocus={!has} onChange={(e) => setText(e.target.value)} className="h-9 w-full rounded-lg border bg-background px-3 outline-none placeholder:text-muted-foreground focus:ring-2 focus:ring-ring max-sm:h-10" />
          {row.score !== null && !row.score_old && keyword.toLowerCase() !== now && <p className="text-muted-foreground">This page’s score is for the old keyword. Score it again after you save.</p>}
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            {row.keyword_source === 'chosen' && <button type="button" className="btn justify-center max-sm:h-10 sm:mr-auto" disabled={busy} onClick={() => void save('')}>Use the suggested keyword</button>}
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={!keyword || busy}>Save</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
