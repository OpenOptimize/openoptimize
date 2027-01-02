// Searches for the site's own name and the rest, told apart by its own words and by Google
// (docs/decisions/0162).
import { useEffect, useState, type FormEvent } from 'react'
import { Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { lines } from '@/lib/filters'
import { count, dayName, MEASURES, plural } from '@/lib/sites'
import type { BrandPreview, BrandSplit, BrandWords, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Change, primary } from './bits'
import { Key, Lines } from './Lines'

const OURS = 'var(--brand)'
const REST = 'var(--foreground)'
const WAYS = {
  words: { title: 'By your brand words', about: 'Searches with one of your words in them, or one letter off. Searches Google anonymizes can’t be read, so they aren’t counted as branded or non-branded.' },
  google: { title: 'By Google', about: 'Google decides which are branded, and you can’t change it. It counts the searches it anonymizes too, from 21 February 2026.' },
} as const
type Of = 'clicks' | 'impressions'

export function Branded({ site, asked, compared, filter, changed, fed }: { site: Site; asked: string; /** Goes up as an import brings days in. */ fed: number; compared: boolean; filter?: (value: 'yes' | 'no') => void; changed: () => void }) {
  const [of, setOf] = useState<Of>('clicks')
  const [editing, setEditing] = useState(false)
  const words = useLoad(() => api.get<BrandWords>(`/sites/${site.id}/brand-words`), [site.id])
  const [saved, setSaved] = useState(0)
  return (
    <div className="space-y-4 px-6 pb-6 max-sm:px-4">
      <div className="flex flex-wrap items-center gap-2">
        <span role="group" aria-label="Figure" className="seg">{(['clicks', 'impressions'] as const).map((m) => <button key={m} aria-pressed={of === m} className="max-sm:h-9!" onClick={() => setOf(m)}>{MEASURES[m]}</button>)}</span>
        <button className="btn ml-auto max-sm:h-10" disabled={!words.data} onClick={() => setEditing(true)}>Brand words{words.data && words.data.words.length > 0 && <span className="tabular-nums text-muted-foreground">{words.data.words.length}</span>}</button>
      </div>
      {words.error && <Notice tone="over">{words.error.message}</Notice>}
      <div className="grid gap-4 @min-[900px]:grid-cols-2">
        <Split site={site} by="words" asked={asked} of={of} compared={compared} saved={`${saved} ${fed}`} filter={filter} add={words.data ? () => setEditing(true) : undefined} />
        <Split site={site} by="google" asked={asked} of={of} compared={compared} saved={`${saved} ${fed}`} />
      </div>
      {editing && words.data && <Words site={site} now={words.data} close={() => setEditing(false)} saved={(next) => { words.set(next); setSaved((n) => n + 1); changed() }} />}
    </div>
  )
}

function Split({ site, by, asked, of, compared, saved, filter, add }: { site: Site; by: keyof typeof WAYS; asked: string; of: Of; compared: boolean; saved: string; filter?: (value: 'yes' | 'no') => void; add?: () => void }) {
  const { data, error, fresh, reload } = useLoad(() => api.get<BrandSplit>(`/sites/${site.id}/performance/brand/${by}?${asked}`), [asked, saved])
  const { title, about } = WAYS[by]
  const { branded, other, neither } = data ?? {}
  const total = (branded?.now[of] ?? 0) + (other?.now[of] ?? 0) + (neither?.[of] ?? 0)
  const share = (n: number) => (total ? `${Math.round((n / total) * 100)}%` : '–')
  const row = (label: string, value: 'yes' | 'no', color: string, side: NonNullable<BrandSplit['branded']>) => (
    <tr>
      <td>{filter ? <button className="block text-left hover:underline" title="Show these queries" onClick={() => filter(value)}><Key color={color}>{label}</Key></button> : <Key color={color}>{label}</Key>}</td>
      <td className="n">{count(side.now[of])}{compared && side.before && <> <Change now={side.now} before={side.before} of={of} /></>}</td>
      <td className="n">{share(side.now[of])}</td>
    </tr>
  )
  return (
    <section aria-label={title} className="min-w-0 rounded-[12px] border p-4">
      <h3 className="font-semibold">{title}</h3>
      <p className="mt-1 text-[12.5px] text-muted-foreground">{about}</p>
      {error ? <div className="mt-3 flex items-center gap-3"><span>{error.message}</span><button className="btn" onClick={() => void reload()}>Try again</button></div>
        : !data ? <p className="mt-3 text-muted-foreground">Loading…</p>
          : !branded || !other ? <div className="mt-4 space-y-3"><p>{data.why}</p>{add && <button className="btn" onClick={add}><Plus className="size-3.5" />Add brand words</button>}</div>
            : (
              <div className={fresh ? '' : 'opacity-60'} aria-busy={!fresh}>
                <table className="ev-table">
                  <thead><tr><th scope="col">Searches</th><th scope="col" className="n">{MEASURES[of]}</th><th scope="col" className="n">Share</th></tr></thead>
                  <tbody>
                    {row('Branded', 'yes', OURS, branded)}
                    {row('Not branded', 'no', REST, other)}
                    {neither && neither[of] > 0 && <tr><td className="text-muted-foreground">{by === 'words' ? 'Anonymized by Google' : 'Not classified by Google'}</td><td className="n">{count(neither[of])}</td><td className="n">{share(neither[of])}</td></tr>}
                  </tbody>
                </table>
                {neither === null && <p className="mb-3 text-[12.5px] text-muted-foreground">Percentages only count searches that could be classified.</p>}
                {data.missing > 0 && <p className="mb-3 text-[12.5px] text-muted-foreground">{plural(data.missing, 'day')} of these dates {data.missing === 1 ? 'has' : 'have'} no answer{data.since && branded.points[0] && branded.points[0].start < data.since ? `. Google began on ${dayName(data.since, true)}` : ''}.</p>}
                <Lines of={of} days={branded.points} lines={[
                  { name: 'Branded', color: OURS, values: branded.points.map((p) => p.now?.[of] ?? null) },
                  { name: 'Not branded', color: REST, values: other.points.map((p) => p.now?.[of] ?? null) },
                ]} />
              </div>
            )}
    </section>
  )
}

const area = 'w-full resize-y rounded-lg border bg-background px-3 py-2 outline-none placeholder:text-muted-foreground focus:ring-2 focus:ring-ring'

function Words({ site, now, close, saved }: { site: Site; now: BrandWords; close: () => void; saved: (next: BrandWords) => void }) {
  const [text, setText] = useState(now.words.join('\n'))
  const [never, setNever] = useState(now.never.join('\n'))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const has = lines(text)
  const sent = JSON.stringify({ words: has, never: lines(never) })
  const [looked, setLooked] = useState(sent)
  useEffect(() => {
    const timer = window.setTimeout(() => setLooked(sent), 500)
    return () => window.clearTimeout(timer)
  }, [sent])
  const found = useLoad(() => (JSON.parse(looked).words.length ? api.post<BrandPreview>(`/sites/${site.id}/brand-words/preview`, JSON.parse(looked)) : Promise.resolve(null)), [looked])
  const more = now.suggested.filter((s) => !has.some((h) => h.toLowerCase() === s.toLowerCase()))
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      saved(await api.put<BrandWords>(`/sites/${site.id}/brand-words`, JSON.parse(sent)))
      close()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Couldn’t save the brand words. Try again.')
      setBusy(false)
    }
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[560px]">
        <form onSubmit={(e) => void submit(e)} className="contents">
          <DialogHeader>
            <DialogTitle className="pr-8 text-[16px] font-semibold leading-snug">Brand words</DialogTitle>
            <DialogDescription>What people call this site, one on each line. Words of five letters or more also match with one typo after the first letter. Names longer than three words must match exactly.</DialogDescription>
          </DialogHeader>
          <textarea aria-label="Brand words" rows={4} spellCheck={false} autoFocus value={text} onChange={(e) => setText(e.target.value)} className={area} />
          {more.length > 0 && <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Suggested"><span className="text-muted-foreground">Suggested</span>{more.map((s) => <button key={s} type="button" className="btn max-w-full max-sm:h-10" onClick={() => setText([...has, s].join('\n'))}><Plus className="size-3.5" /><span className="truncate">{s}</span></button>)}</div>}
          <label className="space-y-1.5"><span className="block font-medium">Never count searches with</span><textarea rows={2} spellCheck={false} value={never} placeholder="One on each line" onChange={(e) => setNever(e.target.value)} className={area} /></label>
          {has.length > 0 && (
            <section aria-label="What these find" className={found.fresh && looked === sent ? '' : 'opacity-60'} aria-busy={!found.fresh || looked !== sent}>
              {found.error ? <p className="text-over">{found.error.message}</p>
                : !found.data ? <p className="text-muted-foreground">Looking…</p>
                  : found.data.first === null ? <p className="text-muted-foreground">There are no searches to look in yet.</p>
                    : found.data.clicks === null ? <p className="text-muted-foreground">Searches for the last 28 days haven’t been imported yet.</p>
                    : found.data.rows.length === 0 ? <p className="text-muted-foreground">No searches in the last 28 days have these.</p>
                      : (
                        <>
                          <p className="mb-2">Finds {plural(found.data.total, 'query', 'queries')} with {plural(found.data.clicks, 'click')} in the last 28 days.</p>
                          <div className="max-h-[200px] overflow-y-auto rounded-lg border">
                            <ul className="divide-y">{found.data.rows.map((r) => <li key={r.query} className="flex items-baseline gap-3 px-3 py-1.5"><span className="min-w-0 wrap-anywhere">{r.query}</span>{r.misspelled && <span className="flex-none text-[12.5px] text-muted-foreground">misspelled</span>}<span className="ml-auto flex-none tabular-nums">{count(r.clicks)}</span></li>)}</ul>
                          </div>
                        </>
                      )}
            </section>
          )}
          {error && <Notice tone="over">{error}</Notice>}
          <DialogFooter>
            <button type="button" className="btn justify-center max-sm:h-10" disabled={busy} onClick={close}>Cancel</button>
            <button className={primary} disabled={busy}>Save</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
