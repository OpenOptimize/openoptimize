// Groups of sites on All sites: which one is shown, its total, and making or changing one (docs/decisions/0221).
import { useState, type ReactNode } from 'react'
import { Check, ChevronDown, Layers, Lock, Plus } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { whyLeft } from '@/lib/all-sites'
import { api } from '@/lib/api'
import { useNarrow } from '@/lib/page'
import { useCan } from '@/lib/session'
import { plural, type Measure } from '@/lib/sites'
import type { AllSites, LeftSite, Site, GroupOfSites } from '@/lib/types'
import { primary } from './bits'
import { PerformanceChart } from './PerformanceChart'

const MEASURES: Measure[] = ['clicks', 'impressions', 'ctr', 'position']

export function PickGroup({ groups, value, set, make }: { groups: GroupOfSites[]; value: GroupOfSites | null; set: (id: string) => void; make?: () => void }) {
  const [open, setOpen] = useState(false)
  const pick = (then: () => void) => {
    setOpen(false)
    then()
  }
  const row = 'nav-item max-sm:h-10'
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button type="button" className="btn min-w-0 max-w-[220px] max-sm:h-10! max-sm:max-w-[150px]" />}>
        <Layers aria-hidden className="size-3.5 flex-none text-muted-foreground" /><span className="sr-only">Group: </span><span className="truncate">{value?.name ?? 'All sites'}</span><ChevronDown aria-hidden className="size-3.5 flex-none text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent align="start" className="max-h-[min(420px,var(--available-height))] w-64 gap-0 overflow-y-auto p-1 text-[13.5px]">
        <button type="button" className={row} aria-pressed={!value} onClick={() => pick(() => set(''))}><span className="flex-1 text-left">All sites</span>{!value && <Check aria-hidden className="size-3.5" />}</button>
        {groups.map((g) => (
          <button key={g.id} type="button" className={row} aria-pressed={g.id === value?.id} onClick={() => pick(() => set(g.id))}>
            <span className="min-w-0 truncate">{g.name}</span>
            {!g.shared && <Lock aria-label="Only you see this" className="size-3 flex-none text-muted-foreground" />}
            <span className="flex-1" />
            {g.id === value?.id ? <Check aria-hidden className="size-3.5" /> : <span className="text-[12.5px] tabular-nums text-muted-foreground"><span className="sr-only">, </span>{g.sites.length}<span className="sr-only"> sites</span></span>}
          </button>
        ))}
        {make && <button type="button" className={`${row} mt-1 border-t`} onClick={() => pick(make)}><Plus aria-hidden className="size-3.5" />New group</button>}
      </PopoverContent>
    </Popover>
  )
}

/** How many of the sites are counted, and which aren't. */
export function Counted({ counted, left, sites, figures = [], title, children }: { counted: string[]; left: LeftSite[]; sites: Site[]; figures?: AllSites['sites']; title: string; children?: ReactNode }) {
  const [open, setOpen] = useState(false)
  const every = counted.length + left.length
  const name = (id: string) => sites.find((s) => s.id === id)?.name ?? 'A site'
  return (
    <div className="text-[12.5px] text-muted-foreground">
      <p className="flex flex-wrap items-center gap-x-3">
        <span title={title}>{left.length ? `${counted.length} of ${plural(every, 'site')} added up` : `${plural(every, 'site')} added up`}{children}</span>
        {left.length > 0 && <button type="button" aria-expanded={open} className="underline underline-offset-2 hover:text-foreground max-sm:min-h-10" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Which are left out?'}</button>}
      </p>
      {open && <ul className="mt-1 space-y-1">{left.map((l) => <li key={l.site_id} className="wrap-anywhere"><span className="font-medium text-foreground">{name(l.site_id)}</span>: {whyLeft(l, name, figures.find((f) => f.id === l.site_id) ?? null)}</li>)}</ul>}
    </div>
  )
}

export function GroupTotal({ name, total, dates, sites, figures }: { name: string; total: NonNullable<AllSites['total']>; dates: AllSites['dates']; sites: Site[]; figures: AllSites['sites'] }) {
  const phone = useNarrow(640)
  if (!total.counted.length && !total.left.length) return null
  return (
    <section aria-label="Total" className="@container space-y-2 pb-2">
      {total.now && dates?.period && <PerformanceChart subject={{ title: 'Google Search performance', site: { name, home: '' } }} measures={MEASURES} now={total.now} before={total.before} points={total.points} period={dates.period} compared={dates.before} height={phone ? 150 : 200} small={phone} />}
      <Counted counted={total.counted} left={total.left} sites={sites} figures={figures} title="Clicks and impressions added up. CTR is all clicks over all impressions, and a site’s position counts by its impressions.">
        {total.partial && '. There could be more: some days are missing or cut short'}
      </Counted>
    </section>
  )
}

/** Makes a group, or changes `group`. */
export function EditGroup({ group, sites, onClose, onSaved }: { group: GroupOfSites | null; sites: Site[]; onClose: () => void; onSaved: (id: string) => void }) {
  const share = useCan()('change')
  const [name, setName] = useState(group?.name ?? '')
  const [shared, setShared] = useState(group?.shared ?? false)
  const [picked, setPicked] = useState(() => new Set(group?.sites))
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  const send = async (work: () => Promise<string>) => {
    setBusy(true)
    setError('')
    try {
      onSaved(await work())
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That didn’t save')
      setBusy(false)
    }
  }
  const save = () => send(async () => {
    const body = { name, shared, sites: [...picked] }
    return (await (group ? api.put<GroupOfSites>(`/site-groups/${group.id}`, body) : api.post<GroupOfSites>('/site-groups', body))).id
  })
  const flip = (id: string) => setPicked((now) => {
    const next = new Set(now)
    if (!next.delete(id)) next.add(id)
    return next
  })
  const listed = [...sites].sort((a, b) => a.name.localeCompare(b.name)).filter((s) => `${s.name} ${s.home}`.toLowerCase().includes(text.trim().toLowerCase()))
  // Someone else's group made private would be out of sight for the person changing it.
  const fixed = !!group && !group.mine
  const box = 'size-4 flex-none accent-(--brand)'
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">{group ? 'Edit group' : 'New group'}</DialogTitle>
          <DialogDescription className="text-[13.5px]">Sites of one client, brand or anything else, with a total of their own.</DialogDescription>
        </DialogHeader>
        <form className="grid min-w-0 gap-3" onSubmit={(e) => { e.preventDefault(); void save() }}>
          <label className="grid gap-1.5"><span className="font-medium">Name</span><Input required autoFocus={!group} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} className="h-9" /></label>
          <fieldset className="grid min-w-0 gap-1.5">
            <legend className="mb-1.5 font-medium">Sites <span className="font-normal text-muted-foreground">{picked.size} chosen</span></legend>
            {sites.length > 8 && <Input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') e.preventDefault() }} placeholder="Search sites" aria-label="Search sites to add" className="h-9" />}
            <div className="max-h-[min(260px,36dvh)] overflow-y-auto rounded-lg border p-1">
              {listed.map((s) => (
                <label key={s.id} className="flex min-h-8 items-center gap-2.5 rounded-md px-2 hover:bg-muted max-sm:min-h-10">
                  <input type="checkbox" className={box} checked={picked.has(s.id)} onChange={() => flip(s.id)} /><span className="min-w-0 truncate">{s.name}</span>
                </label>
              ))}
              {!listed.length && <p className="px-2 py-1.5 text-muted-foreground">No sites match</p>}
            </div>
          </fieldset>
          {share && !fixed && <label className="flex min-h-8 items-center gap-2.5"><input type="checkbox" className={box} checked={shared} onChange={(e) => setShared(e.target.checked)} />Share with everyone in this workspace</label>}
          {error && <Notice tone="over">{error}</Notice>}
          <div className="flex flex-wrap items-center justify-end gap-2">
            {group && (sure
              ? <button type="button" className="btn mr-auto text-over" disabled={busy} onClick={() => void send(async () => { await api.delete(`/site-groups/${group.id}`); return '' })}>Delete the group, keep its sites</button>
              : <button type="button" className="btn mr-auto" disabled={busy} onClick={() => setSure(true)}>Delete</button>)}
            <button type="button" className="btn" disabled={busy} onClick={onClose}>Cancel</button>
            <button disabled={busy || !name.trim()} className={primary}>{group ? 'Save' : 'Make group'}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
