import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ArrowLeft, Search } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, ApiError } from '@/lib/api'
import { useSession } from '@/lib/session'
import { loadSites, useSites } from '@/lib/sites'
import type { BriefFull } from '@/lib/types'
import { useTitle } from '@/lib/page'

const devices = [{ code: 'desktop', name: 'Desktop' }, { code: 'mobile', name: 'Mobile' }]
const NO_SITE = 'none'
const LAST_MARKET = 'openoptimize.market'

function Pick({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: { code: string; name: string }[] }) {
  return (
    <Select value={value} onValueChange={(v) => v && onChange(v)} items={options.map((o) => ({ value: o.code, label: o.name }))}>
      <SelectTrigger aria-label={label} className="h-8 max-w-full gap-2 rounded-lg px-3 font-medium text-[13.5px]"><SelectValue className="block! min-w-0 truncate" /></SelectTrigger>
      <SelectContent>{options.map((o) => <SelectItem key={o.code} value={o.code}>{o.name}</SelectItem>)}</SelectContent>
    </Select>
  )
}

export function NewBrief() {
  const navigate = useNavigate()
  const { meta } = useSession()
  const [keyword, setKeyword] = useState('')
  const [country, setCountry] = useState(() => localStorage.getItem(LAST_MARKET) ?? 'AU')
  const [device, setDevice] = useState('desktop')
  const [alsoText, setAlsoText] = useState('')
  const { sites } = useSites()
  // The default site, until another is picked.
  const [picked, setPicked] = useState<string | null>(null)
  const site = (picked === NO_SITE || sites?.some((s) => s.id === picked) ? picked : null) ?? sites?.find((s) => s.is_default)?.id ?? NO_SITE
  const [choosePages, setChoosePages] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useTitle('New brief')
  const markets = meta?.markets ?? [{ code: 'AU', name: 'Australia' }]
  const also = alsoText.split(/[,\n]/).map((k) => k.trim()).filter(Boolean)

  useEffect(() => {
    if (meta && !meta.markets.some((m) => m.code === country)) setCountry(meta.markets[0]?.code ?? 'AU')
  }, [meta, country])

  const build = async (e?: FormEvent) => {
    e?.preventDefault()
    if (!keyword.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const brief = await api.post<BriefFull>('/briefs', { keyword, country, language: 'en', device, also, choose_pages: choosePages, ...(sites?.length ? { site: site === NO_SITE ? null : site } : {}) })
      localStorage.setItem(LAST_MARKET, country)
      navigate(`/briefs/${brief.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Couldn’t start the brief. Try again.')
      setBusy(false)
      // It may be that the site has gone.
      void loadSites()
    }
  }

  return (
    <div className="card h-full overflow-y-auto">
      <div className="mx-auto max-w-[780px] px-8 pb-16 pt-10 max-sm:px-4 max-sm:pb-10 max-sm:pt-5">
        <Link to="/briefs" className="-ml-2 inline-flex h-7 items-center gap-1.5 rounded-lg px-2 text-muted-foreground hover:bg-accent hover:text-foreground"><ArrowLeft className="size-4" />Briefs</Link>
        <h1 className="mt-4 text-[20px] font-bold tracking-[-0.02em]">New brief</h1>
        <p className="mt-1 text-muted-foreground">Enter the keyword you want to rank for.</p>

        {meta && !meta.search_ready && (
          <div className="mt-5"><Notice>No search key is set, so a brief cannot be built yet. Add DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD to your .env file and restart.</Notice></div>
        )}

        <form onSubmit={build} onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') void build() }}>
          <div className="mt-6 flex h-14 items-center gap-3 rounded-[14px] border bg-muted px-4 has-[input:focus-visible]:border-(--brand) has-[input:focus-visible]:ring-1 has-[input:focus-visible]:ring-(--brand) max-sm:h-auto max-sm:flex-wrap max-sm:gap-2.5 max-sm:p-3">
            <div className="flex min-w-0 flex-1 items-center gap-3 max-sm:basis-full">
              <Search className="size-5 flex-none text-muted-foreground" />
              <input aria-label="Keyword" autoFocus value={keyword} maxLength={120} onChange={(e) => setKeyword(e.target.value)} placeholder="Type a keyword" className="min-w-0 flex-1 bg-transparent text-[17px] font-semibold tracking-tight outline-none placeholder:font-normal placeholder:text-muted-foreground" />
            </div>
            <button type="submit" disabled={!keyword.trim() || busy} className="flex h-9 flex-none items-center justify-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-4 font-semibold text-primary-foreground disabled:opacity-40 max-sm:w-full">{busy ? 'Starting…' : choosePages ? 'Find ranking pages' : 'Build brief'}<kbd className="bg-transparent! text-primary-foreground! opacity-60 shadow-none! max-sm:hidden">⌘↵</kbd></button>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Pick label="Country" value={country} onChange={setCountry} options={markets} />
            <Pick label="Device" value={device} onChange={setDevice} options={devices} />
            <span className="flex h-8 items-center rounded-lg border px-3 font-medium text-muted-foreground">English</span>
            <span className="basis-full text-[12.5px] text-muted-foreground">Takes about two minutes. Uses one DataForSEO search per keyword, and one more if there are too few results.</span>
          </div>
          <div className="box mt-5 divide-y">
            {sites && sites.length > 0 && (
              <div className="flex items-center gap-4 px-4 py-2 max-sm:flex-wrap max-sm:gap-x-3 max-sm:gap-y-1.5">
                <span className="w-28 flex-none font-medium max-sm:w-auto max-sm:flex-1">Site</span>
                <span className="min-w-0 flex-1 text-muted-foreground max-sm:order-last max-sm:basis-full">We’ll suggest internal links to its pages.</span>
                <span className="min-w-0 max-w-[55%]"><Pick label="Site" value={site} onChange={setPicked} options={[...sites.map((s) => ({ code: s.id, name: s.name })), { code: NO_SITE, name: 'No site' }]} /></span>
              </div>
            )}
            <label className={`flex items-center gap-4 ${sites?.length ? '' : 'rounded-t-[inherit]'} px-4 py-3 has-focus-visible:ring-2 has-focus-visible:ring-inset has-focus-visible:ring-ring max-sm:flex-col max-sm:items-stretch max-sm:gap-1.5`}>
              <span className="w-28 flex-none font-medium max-sm:w-auto">Also cover</span>
              <input aria-describedby="also-hint" value={alsoText} onChange={(e) => setAlsoText(e.target.value)} placeholder="Optional, separated by commas" className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted-foreground" />
              <span id="also-hint" className="flex-none text-[12.5px] text-muted-foreground">{also.length > 0 ? `${also.length + 1} searches` : 'One search each'}</span>
            </label>
            <div className="flex items-center gap-4 px-4 py-3 max-sm:flex-wrap max-sm:gap-x-3 max-sm:gap-y-1.5">
              <span id="choose-label" className="w-28 flex-none font-medium max-sm:w-auto max-sm:flex-1">Choose pages</span>
              <span className="min-w-0 flex-1 text-muted-foreground max-sm:order-last max-sm:basis-full">Stop after the search and pick which results the brief reads.</span>
              <button type="button" role="switch" aria-checked={choosePages} aria-labelledby="choose-label" className="toggle" onClick={() => setChoosePages(!choosePages)} />
            </div>
          </div>
        </form>
        {error && <div className="mt-4"><Notice tone="over">{error}</Notice></div>}

        <h2 className="mt-9 font-semibold">What happens next</h2>
        <ol className="box mt-2.5 divide-y">
          {[
            ['Search', 'Finds the top results for each keyword.'],
            ['Read', 'Reads the first ten articles, and up to five for each extra keyword. Videos, forums, shops and thin pages are skipped.'],
            ['Choose terms', 'Picks the words and phrases those pages share, with a target range for each.'],
            ['Score', 'Scores your draft out of 100 as you type.'],
          ].map(([name, text], i) => (
            <li key={name} className="flex items-baseline gap-4 px-4 py-3 max-sm:flex-wrap max-sm:gap-x-2.5 max-sm:gap-y-1">
              <span className="w-4 flex-none text-[12px] tabular-nums text-muted-foreground">{i + 1}</span>
              <span className="w-28 flex-none font-medium max-sm:w-auto">{name}</span>
              <span className="text-muted-foreground max-sm:basis-full max-sm:pl-[26px]">{text}</span>
            </li>
          ))}
        </ol>
      </div>
    </div>
  )
}
