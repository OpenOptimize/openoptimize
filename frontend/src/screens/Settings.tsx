import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, NavLink, useParams, useSearchParams } from 'react-router'
import { Building2, ChevronLeft, ChevronRight, Globe, Minus, Plug, Plus, Receipt, SlidersHorizontal, Users, Webhook } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { GoogleConnection } from '@/components/GoogleConnection'
import { Sites } from '@/components/Sites'
import { WordPressConnections } from '@/components/WordPressConnections'
import { WorkspaceData } from '@/components/WorkspaceData'
import { api, ApiError } from '@/lib/api'
import type { AiWeights } from '@openoptimize/scorer'
import type { ScoreSplit, WorkspaceSettings } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useCan, useSignedIn } from '@/lib/session'
import { useNarrow } from '@/lib/page'
import type { Action } from '@/lib/roles'
import { People } from './People'
import { Automation } from './Automation'
import { Usage } from './Usage'
import { AI_PARTS, DEFAULT_SPLIT, isDefaultSplit, matchingPreset, sameSplit, SCORE_PARTS, SCORE_PRESETS, shortSplit } from '@/lib/weights'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

function clamp(n: number): number {
  return Math.max(0, Math.min(100, Math.round(n)))
}

function WeightControl({ label, value, onChange, disabled }: { label: string; value: number; onChange: (v: number) => void; disabled?: boolean }) {
  return (
    <span className="flex flex-none items-center gap-1">
      <button
        type="button"
        disabled={disabled || value <= 0}
        aria-label={`Decrease ${label}`}
        className="grid size-7 place-items-center rounded-lg border hover:bg-accent disabled:opacity-40"
        onClick={() => onChange(clamp(value - 5))}
      >
        <Minus className="size-3.5" />
      </button>
      <label className="flex items-center">
        <input
          type="number"
          inputMode="numeric"
          min={0}
          max={100}
          step={1}
          disabled={disabled}
          aria-label={`${label} weight`}
          value={value}
          onChange={(e) => {
            const raw = e.target.value
            onChange(raw === '' ? 0 : clamp(Number(raw)))
          }}
          className="h-7 w-12 rounded-lg border bg-transparent px-1 text-center font-semibold tabular-nums outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
        />
        <span className="ml-1 text-muted-foreground">%</span>
      </label>
      <button
        type="button"
        disabled={disabled || value >= 100}
        aria-label={`Increase ${label}`}
        className="grid size-7 place-items-center rounded-lg border hover:bg-accent disabled:opacity-40"
        onClick={() => onChange(clamp(value + 5))}
      >
        <Plus className="size-3.5" />
      </button>
    </span>
  )
}

/**
 * The sections of Settings, each at its own address (decision 0038, amended for #274). A section
 * shows only to a role that can change something in it: today that is owners and admins for all
 * of them, so members, viewers and guests have no Settings. They read the workspace's split on
 * How scores work.
 */
export const SECTIONS: { slug: string; label: string; icon: typeof Building2; need: Action }[] = [
  { slug: 'workspace', label: 'Workspace', icon: Building2, need: 'manage' },
  { slug: 'scoring', label: 'Scoring', icon: SlidersHorizontal, need: 'manage' },
  { slug: 'sites', label: 'Sites', icon: Globe, need: 'manage' },
  { slug: 'people', label: 'People', icon: Users, need: 'manage' },
  { slug: 'integrations', label: 'Integrations', icon: Plug, need: 'manage' },
  { slug: 'api', label: 'API and webhooks', icon: Webhook, need: 'manage' },
  { slug: 'usage', label: 'Usage and budget', icon: Receipt, need: 'manage' },
]

/** The sections this person's role can use, in menu order. */
export function useSettingsSections() {
  const can = useCan()
  return SECTIONS.filter((s) => can(s.need))
}

/** A section built here rather than a screen of its own: a panel with a heading and a scrolling body. */
function Panel({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title={title} sub={sub} />
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-10 max-sm:px-4 max-sm:pb-8">
        <div className="max-w-[720px]">{children}</div>
      </div>
    </div>
  )
}

function WorkspaceSection() {
  const signedIn = useSignedIn()?.workspace
  // Only an owner can delete the workspace; an admin can export it.
  const what = useCan()('own') ? 'Export or delete' : 'Export'
  return (
    <Panel title="Workspace" sub={`${what} ${signedIn ? signedIn.name : 'this workspace'}.`}>
      <div className="[&>section:first-child]:mt-0">
        <WorkspaceData signedIn={signedIn} />
      </div>
    </Panel>
  )
}

function SitesSection() {
  return (
    <Panel title="Sites">
      <Sites />
    </Panel>
  )
}

/** The outside accounts a workspace signs in to once. Each site then picks what it uses. */
function IntegrationsSection() {
  return (
    <Panel title="Integrations">
      <GoogleConnection />
      <WordPressConnections />
    </Panel>
  )
}

/**
 * Unsaved changes live in Settings, not here, so looking at another section and coming back keeps
 * them, as one long Settings page did. Null means no changes: the saved split shows.
 */
type Draft = { draft: ScoreSplit | null; setDraft: (s: ScoreSplit | null) => void; aiDraft: AiWeights | null; setAiDraft: (s: AiWeights | null) => void }

/** The AI search score's split. Unlike the content score's, it applies to every draft at once. */
function AiSplit({ data, draft, setDraft, onSaved }: { data: WorkspaceSettings; draft: AiWeights | null; setDraft: (s: AiWeights | null) => void; onSaved: (s: WorkspaceSettings) => void }) {
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ tone: 'low' | 'over'; text: string } | null>(null)
  const manage = data.can_manage
  const split = draft ?? data.ai_score_split
  const total = AI_PARTS.reduce((n, p) => n + split[p.id], 0)
  const same = (a: AiWeights, b: AiWeights) => AI_PARTS.every((p) => a[p.id] === b[p.id])
  const choose = (next: AiWeights) => { setDraft(next); setSaid(null) }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!manage || busy || total !== 100) return
    setBusy(true)
    setSaid(null)
    try {
      onSaved(await api.put<WorkspaceSettings>('/settings', { ai_score_split: split }))
      setDraft(null)
      setSaid({ tone: 'low', text: 'AI search score split saved. Every draft uses it now.' })
    } catch (err) {
      setSaid({ tone: 'over', text: err instanceof ApiError ? err.message : 'Something went wrong. Try again.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="mt-10" aria-label="AI search score split" onSubmit={(e) => void submit(e)}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">AI search score split</h2>
        <span className="tag h-[22px]! px-2! text-[11.5px]!" data-status={total === 100 ? 'ok' : 'over'}>{total === 100 ? 'Adds up to 100' : `Adds up to ${total}, needs 100`}</span>
      </div>
      <p className="mt-1 text-muted-foreground">A separate score, with its own 100 points. A change applies to every draft at once, with nothing to rebuild or check again. One that is open now follows when it is reloaded.</p>
      <div className="mt-4 flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-track">
        {AI_PARTS.map((p) => <span key={p.id} className="bg-foreground transition-[flex-grow] duration-200" style={{ flexGrow: split[p.id], opacity: p.shade }} />)}
      </div>
      <div className="box mt-4 divide-y">
        {AI_PARTS.map((p) => (
          <div key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3.5 max-sm:gap-x-3 max-sm:px-3.5">
            <div className="flex min-w-0 flex-[1_1_16rem] items-center gap-4 max-sm:gap-3">
              <i className="size-2.5 flex-none rounded-full bg-foreground" style={{ opacity: p.shade }} />
              <div className="min-w-0 flex-1"><div className="font-medium">{p.name}</div><p className="text-muted-foreground">{p.text}</p></div>
            </div>
            <div className="max-sm:ml-[22px]">
              {manage
                ? <WeightControl label={p.name} value={split[p.id]} disabled={busy} onChange={(v) => choose({ ...split, [p.id]: v })} />
                : <span className="font-semibold tabular-nums">{split[p.id]}%</span>}
            </div>
          </div>
        ))}
      </div>
      {manage && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
          <button type="submit" className={primary} disabled={busy || total !== 100 || same(split, data.ai_score_split)}>{busy ? 'Saving…' : 'Save AI split'}</button>
          <button type="button" className="btn" disabled={busy || same(split, data.default_ai_score_split)} onClick={() => choose(data.default_ai_score_split)}>Reset AI split</button>
        </div>
      )}
      {said && <div className="mt-4"><Notice tone={said.tone}>{said.text}</Notice></div>}
    </form>
  )
}

function ScoringSection({ draft, setDraft, aiDraft, setAiDraft }: Draft) {
  const { data, error, loading, set } = useLoad(() => api.get<WorkspaceSettings>('/settings'), [])
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<{ tone: 'low' | 'over'; text: string } | null>(null)
  const split = draft ?? data?.score_split ?? DEFAULT_SPLIT

  // Only owners and admins reach this section, but the server has the last word: if it says no,
  // the split shows without controls rather than offering changes it would refuse.
  const manage = data?.can_manage ?? false
  const saved = data?.score_split ?? DEFAULT_SPLIT
  const total = split.coverage + split.usage + split.structure
  const dirty = Boolean(data) && !sameSplit(split, saved)
  const activePreset = matchingPreset(split)

  const choose = (next: ScoreSplit) => {
    setDraft(next)
    setSaid(null)
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!manage || busy || total !== 100) return
    setBusy(true)
    setSaid(null)
    try {
      const updated = await api.put<WorkspaceSettings>('/settings', { score_split: split })
      set(updated)
      setDraft(null)
      setSaid({ tone: 'low', text: 'Score split saved. New and rebuilt briefs will use it.' })
    } catch (err) {
      setSaid({ tone: 'over', text: err instanceof ApiError ? err.message : 'Something went wrong. Try again.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title="Scoring"
      sub="How new and rebuilt briefs split the 100 points."
    >
      {error && <div className="mb-4"><Notice tone="over">{error.message}</Notice></div>}
      {!data && loading ? (
        <p className="py-10 text-muted-foreground">Loading…</p>
      ) : data && (
        <form onSubmit={(e) => void submit(e)}>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-semibold">Score split</h2>
            <span className="tag h-[22px]! px-2! text-[11.5px]!" data-status={total === 100 ? 'ok' : 'over'}>
              {total === 100 ? 'Adds up to 100' : `Adds up to ${total}, needs 100`}
            </span>
          </div>
          <p className="mt-1 text-muted-foreground">
            Existing briefs keep the split they were built with.
          </p>

          <div className="mt-4 flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-track">
            {SCORE_PARTS.map((p) => (
              <span
                key={p.id}
                className="bg-foreground transition-[flex-grow] duration-200"
                style={{ flexGrow: split[p.id], opacity: p.shade }}
              />
            ))}
          </div>

          <div className="mt-5">
            <div className="text-[12.5px] font-medium text-muted-foreground">Presets</div>
            <div className="mt-2 grid grid-cols-2 gap-2 max-sm:grid-cols-1" role="group" aria-label="Score split presets">
              {SCORE_PRESETS.map((preset) => {
                const selected = activePreset?.id === preset.id
                return (
                  <button
                    key={preset.id}
                    type="button"
                    disabled={!manage || busy}
                    aria-pressed={selected}
                    onClick={() => choose(preset.split)}
                    className={`box flex flex-col gap-0.5 px-3.5 py-2.5 text-left transition-colors disabled:opacity-70 ${selected ? 'bg-muted ring-1 ring-foreground/25' : 'hover:bg-muted/60'}`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="font-medium">{preset.name}</span>
                      <span className="font-mono text-[12px] tabular-nums text-muted-foreground">{shortSplit(preset.split)}</span>
                    </span>
                    <span className="text-[12.5px] text-muted-foreground">{preset.note}</span>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="box mt-4 divide-y">
            {SCORE_PARTS.map((p) => (
              // Wraps by its own room, so the stepper drops below the text beside the Settings list.
              <div key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3.5 max-sm:gap-x-3 max-sm:px-3.5">
                <div className="flex min-w-0 flex-[1_1_16rem] items-center gap-4 max-sm:gap-3">
                  <i className="size-2.5 flex-none rounded-full bg-foreground" style={{ opacity: p.shade }} />
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">{p.name}</div>
                    <p className="text-muted-foreground">{p.text}</p>
                  </div>
                </div>
                <div className="max-sm:ml-[22px]">
                  {manage ? (
                    <WeightControl label={p.name} value={split[p.id]} disabled={busy} onChange={(v) => choose({ ...split, [p.id]: v })} />
                  ) : (
                    <span className="font-semibold tabular-nums">{split[p.id]}%</span>
                  )}
                </div>
              </div>
            ))}
          </div>

          <p className="mt-2.5 text-[12.5px] text-muted-foreground">
            Writers see the split a brief uses when they open its content score. <Link to="/how-scores-work" className="underline underline-offset-2 hover:text-foreground">How scores work</Link> explains the whole recipe.
          </p>

          {manage ? (
            <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
              <button type="submit" className={primary} disabled={busy || total !== 100 || !dirty}>
                {busy ? 'Saving…' : 'Save changes'}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy || isDefaultSplit(split)}
                onClick={() => choose(data.default_score_split)}
              >
                Reset to defaults
              </button>
              {/* Said here only: the people who chose the split are the ones who need to know it is not the default. */}
              {!isDefaultSplit(saved) && (
                <span className="text-[12.5px] text-muted-foreground">
                  Your workspace uses its own split. The default is {shortSplit(data.default_score_split)}.
                </span>
              )}
            </div>
          ) : (
            <p className="mt-4 text-[12.5px] text-muted-foreground">Only an owner or admin can change the workspace score split.</p>
          )}

          {said && <div className="mt-4"><Notice tone={said.tone}>{said.text}</Notice></div>}
        </form>
      )}
      {data && <AiSplit data={data} draft={aiDraft} setDraft={setAiDraft} onSaved={set} />}
      <GoogleLanguage />
    </Panel>
  )
}

/** Whether the server has a Google key. The key is set on the server and never shown. */
function GoogleLanguage() {
  const ready = useSignedIn()?.meta?.language_ready
  if (ready === undefined) return null
  return (
    <section aria-label="Google language data" className="mt-8 border-t pt-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">Google language data</h2>
        <span className="tag h-[22px]! px-2! text-[11.5px]!" data-status={ready ? 'ok' : undefined}>{ready ? 'On' : 'Off'}</span>
      </div>
      <p className="mt-1 text-muted-foreground">
        With a Google key, English briefs also use the words Google recognises on the ranking pages. Your draft is never sent for this. The key is set on the server, for every workspace.
      </p>
      <p className="mt-2 text-muted-foreground">
        Adding or removing the key can change a draft's score, but only once its brief is rebuilt.
      </p>
    </section>
  )
}

const BODIES: Record<string, (d: Draft) => ReactNode> = {
  workspace: () => <WorkspaceSection />,
  scoring: (d) => <ScoringSection {...d} />,
  sites: () => <SitesSection />,
  people: () => <People />,
  integrations: () => <IntegrationsSection />,
  api: () => <Automation />,
  usage: () => <Usage />,
}

/**
 * One Settings screen. From 640 px up the sections are listed beside the open one; on a phone
 * /settings is the list and each section opens on its own, with a way back to the list.
 */
function focusHeading(within: HTMLElement | null) {
  const heading = within?.querySelector<HTMLElement>('h1')
  if (!heading) return
  if (!heading.hasAttribute('tabindex')) heading.tabIndex = -1
  heading.focus()
}

/** Compared, not put in a selector: an address can carry any characters. */
function focusLink(within: HTMLElement | null, slug: string | undefined) {
  const links = within?.querySelectorAll<HTMLAnchorElement>('a') ?? []
  ;[...links].find((a) => a.getAttribute('href') === `/settings/${slug}`)?.focus()
}

export function Settings() {
  const { section } = useParams()
  const [query] = useSearchParams()
  const sections = useSettingsSections()
  const phone = useNarrow(640)
  const seesAll = useCan()('see_all')
  const body = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLElement>(null)
  const navRef = useRef<HTMLElement>(null)
  const [draft, setDraft] = useState<ScoreSplit | null>(null)
  const [aiDraft, setAiDraft] = useState<AiWeights | null>(null)
  // The phone list's link that has focus, kept when a wider window takes the list away.
  const listFocus = useRef<string | null>(null)
  const was = useRef<string | null | undefined>(null)
  const wasPhone = useRef(phone)

  // On a phone the link pressed goes away with the page it was on, so focus would fall back to the
  // top of the app. Put it on the section's heading going in (from the list, or from a link elsewhere
  // that left focus nowhere), and on the section's link coming back.
  useEffect(() => {
    const first = was.current === null
    const from = was.current ?? undefined
    const resized = wasPhone.current !== phone
    was.current = section
    wasPhone.current = phone
    // Left the phone list by opening a section: the link that had focus is gone, and so is its claim.
    if (phone && section) listFocus.current = null
    // Widened from the phone list with a link focused: that section opens, and its link keeps focus.
    if (!phone && from === undefined && !first && section && listFocus.current === section) {
      listFocus.current = null
      focusLink(navRef.current, section)
      return
    }
    // Crossing 640 px swaps the list for the back link: if that took the focused control with it,
    // focus the heading on a phone, or the open section's link beside it.
    if (resized && from === section) {
      if (document.activeElement && document.activeElement !== document.body) return
      if (phone) focusHeading(body.current)
      else focusLink(navRef.current, section)
      return
    }
    if (!phone || (!first && from === section)) return
    if (section) {
      if (first && document.activeElement && document.activeElement !== document.body) return
      focusHeading(body.current)
    } else if (from) {
      focusLink(list.current, from)
    }
  }, [section, phone])

  // Back from approving a password in WordPress, with a role here that can't use it.
  if (section === 'integrations' && query.has('problem') && !sections.some((s) => s.slug === section)) {
    return (
      <Panel title="Integrations">
        <Notice tone="over">Nothing was connected: your role in this workspace can't connect WordPress sites. If you started from another workspace, switch back to it and connect the site again. Revoke the password WordPress just made.</Notice>
      </Panel>
    )
  }
  // Nothing here this role can change: those who read every brief find the split on How scores work.
  if (sections.length === 0) return <Navigate to={section === 'scoring' && seesAll ? '/how-scores-work' : '/briefs'} replace />
  const open = sections.find((s) => s.slug === section)
  const widened = listFocus.current && sections.some((s) => s.slug === listFocus.current) ? listFocus.current : null
  if (!section && !phone) return <Navigate to={`/settings/${widened ?? sections[0].slug}`} replace />
  if (section && !open) return <Navigate to={section === 'scoring' ? '/how-scores-work' : '/settings'} replace />

  if (!open) {
    return (
      <div className="card flex h-full flex-col overflow-hidden">
        <Head title="Settings" sub="How this workspace is set up." />
        <nav ref={list} aria-label="Settings" className="min-h-0 flex-1 overflow-y-auto px-3 pb-4">
          {sections.map((s) => (
            <Link key={s.slug} to={`/settings/${s.slug}`} className="nav-item h-11! text-foreground" onFocus={() => { listFocus.current = s.slug }} onBlur={() => { listFocus.current = null }}>
              <s.icon className="size-4 flex-none text-muted-foreground" />
              <span className="flex-1">{s.label}</span>
              <ChevronRight className="size-4 flex-none text-muted-foreground" />
            </Link>
          ))}
        </nav>
      </div>
    )
  }

  // One tree for both layouts, with the section always in the same place: crossing 640 px must
  // never remount it and lose what is open in it (a new token's one-time copy, say).
  return (
    <div className={phone ? 'flex h-full flex-col gap-2' : 'flex h-full gap-2'}>
      {phone ? (
        <Link to="/settings" className="nav-item w-auto! flex-none self-start">
          <ChevronLeft className="size-4 flex-none" />Settings
        </Link>
      ) : (
        <nav ref={navRef} aria-label="Settings" className="card w-[208px] flex-none overflow-y-auto p-3">
          <div className="flex h-7 items-center px-2.5 text-[12px] font-medium text-muted-foreground">Settings</div>
          {sections.map((s) => (
            <NavLink key={s.slug} to={`/settings/${s.slug}`} className="nav-item">
              <s.icon className="size-4 flex-none" />
              <span className="whitespace-nowrap">{s.label}</span>
            </NavLink>
          ))}
        </nav>
      )}
      <div ref={body} className={phone ? 'min-h-0 flex-1' : 'min-w-0 flex-1'}>{BODIES[open.slug]({ draft, setDraft, aiDraft, setAiDraft })}</div>
    </div>
  )
}
