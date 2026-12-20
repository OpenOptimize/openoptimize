import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate, useSearchParams } from 'react-router'
import { CircleHelp, FileText, Inbox, Link2, LogOut, Plus, Receipt, Search, Settings, SlidersHorizontal, UserRound, Users, Webhook } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { BudgetAsk } from './BudgetAsk'
import { initials } from '@/lib/format'
import { useLook } from '@/lib/look'
import { roleLabel, type Action } from '@/lib/roles'
import { useSession } from '@/lib/session'
import { LOOP_SMALL } from '@/brand/loop'

export const DOCS = 'https://github.com/OpenOptimize/openoptimize/blob/main/docs/methodology/README.md'
export const GUIDE = 'https://docs.openoptimize.io/'

// Only what exists. Later tools get a place here when they are built, not before.
// Each item shows only to a role that can use it (decision 0051); a guest sees their briefs.
const menu: { group: string; items: { to: string; label: string; icon: typeof FileText; need: Action; guest?: boolean }[] }[] = [
  { group: 'Content', items: [
    { to: '/briefs', label: 'Briefs', icon: FileText, need: 'see' },
    { to: '/my-briefs', label: 'My briefs', icon: Inbox, need: 'see', guest: true },
    { to: '/links', label: 'Shared links', icon: Link2, need: 'change' },
    { to: '/scoring', label: 'Scoring', icon: SlidersHorizontal, need: 'see_all' },
  ] },
  { group: 'Workspace', items: [
    { to: '/people', label: 'People', icon: Users, need: 'change' },
    { to: '/automation', label: 'API and webhooks', icon: Webhook, need: 'change' },
    { to: '/usage', label: 'Usage', icon: Receipt, need: 'manage' },
    { to: '/settings', label: 'Settings', icon: Settings, need: 'change' },
  ] },
]

/** The name alone. Its O is the loop, so the loop is never set beside it. */
/** The name with its loop. Everything in it is sized from the text, so one number scales the lot. */
export function Logo({ size = 17 }: { size?: number }) {
  return (
    <span role="img" aria-label="OpenOptimize" className="whitespace-nowrap font-bold tracking-[-0.025em]" style={{ fontFamily: 'var(--font-display)', fontSize: size }}>
      <span className="-ml-[0.16em] inline-block -rotate-[1.6deg] rounded-[0.14em_0.3em_0.2em_0.26em] bg-(--hl) pl-[0.16em] pr-[0.14em] leading-[1.1] text-(--hl-ink)">
        <svg viewBox="0 0 32 32" aria-hidden className="-ml-[0.07em] -mr-[0.1em] inline-block size-[0.94em] overflow-visible align-[-0.15em]"><path d={LOOP_SMALL} fill="currentColor" /></svg>pen
      </span>Optimize
    </span>
  )
}

function BriefSearch() {
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const input = useRef<HTMLInputElement>(null)
  const onList = location.pathname === '/briefs'
  const [text, setText] = useState(onList ? params.get('q') ?? '' : '')

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        input.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  useEffect(() => {
    if (!onList) setText('')
  }, [onList])

  return (
    <label className="search mx-auto flex h-9 w-[340px] min-w-0 shrink items-center gap-2.5 rounded-full border bg-muted px-3.5 text-muted-foreground focus-within:text-foreground hover:text-foreground max-sm:w-auto max-sm:flex-1 max-sm:gap-1.5 max-sm:px-2.5">
      <Search className="size-4 flex-none" />
      <input
        ref={input}
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          // On the list, a search keeps its folder, tag and other filters and starts from page one.
          const next = new URLSearchParams(onList ? params : undefined)
          next.delete('page')
          if (e.target.value) next.set('q', e.target.value)
          else next.delete('q')
          navigate(next.toString() ? `/briefs?${next}` : '/briefs', { replace: onList })
        }}
        placeholder="Search briefs and keywords"
        aria-label="Search briefs and keywords"
        className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground"
      />
      <kbd className="ml-auto max-sm:hidden">⌘K</kbd>
    </label>
  )
}

function Account() {
  const { user, workspace, signOut } = useSession()
  const [look, change] = useLook()
  return (
    <Popover>
      <PopoverTrigger render={<button aria-label="Account" className="ml-1 grid size-8 place-items-center rounded-full bg-accent text-[12px] font-semibold" />}>
        {initials(user.name || user.email)}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64 gap-3 p-3 text-[13.5px]">
        <div>
          <div className="font-semibold">{user.name || user.email}</div>
          <div className="text-muted-foreground">{user.email}</div>
          <div className="mt-0.5 text-[12.5px] text-muted-foreground">{roleLabel(workspace.role)} in {workspace.name}</div>
        </div>
        <div className="flex items-center justify-between">
          <span>Theme</span>
          <div className="seg">
            <button aria-pressed={look.theme === 'system'} onClick={() => change({ ...look, theme: 'system' })}>System</button>
            <button aria-pressed={look.theme === 'dark'} onClick={() => change({ ...look, theme: 'dark' })}>Dark</button>
            <button aria-pressed={look.theme === 'light'} onClick={() => change({ ...look, theme: 'light' })}>Light</button>
          </div>
        </div>
        <NavLink to="/account" className="btn justify-center"><UserRound className="size-4" />Account</NavLink>
        {workspace.role !== 'guest' && <NavLink to="/my-briefs" className="btn justify-center"><Inbox className="size-4" />Briefs given to me</NavLink>}
        <button className="btn justify-center" onClick={() => void signOut()}><LogOut className="size-4" />Sign out</button>
      </PopoverContent>
    </Popover>
  )
}

export function Shell() {
  const navigate = useNavigate()
  const location = useLocation()
  const { can, workspace } = useSession()
  const inBriefs = location.pathname.startsWith('/briefs')
  const groups = menu
    .map((g) => ({ ...g, items: g.items.filter((it) => can(it.need) && (!it.guest || workspace.role === 'guest')) }))
    .filter((g) => g.items.length > 0)
  return (
    <div className="flex h-full flex-col text-[13.5px]">
      <a href="#main" className="skip-link">Skip to content</a>
      <header className="flex h-[52px] flex-none items-center gap-2 px-3 max-sm:gap-1.5 max-sm:px-2">
        <NavLink to="/briefs" aria-label="OpenOptimize: briefs" className="flex h-9 w-[220px] flex-none items-center rounded-lg px-2 hover:bg-accent max-xl:w-auto max-sm:px-1"><Logo /></NavLink>
        <BriefSearch />
        <div className="flex w-[220px] flex-none items-center justify-end gap-1 max-xl:w-auto">
          <a href={GUIDE} target="_blank" rel="noreferrer" aria-label="User guide" title="User guide" className="grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"><CircleHelp className="size-[18px]" /></a>
          <Account />
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        {/* Below 1280px the menu is a rail of icons, so the writing page keeps its width. */}
        <aside className="flex w-[232px] flex-none flex-col overflow-y-auto px-3 pb-3 max-xl:w-[56px] max-xl:px-2">
          {can('change') && <button onClick={() => navigate('/briefs/new')} title="New brief" className="mb-3 flex h-9 flex-none items-center justify-center gap-2 rounded-[10px] bg-primary font-semibold text-primary-foreground hover:opacity-90"><Plus className="size-4" /><span className="max-xl:sr-only">New brief</span></button>}
          {groups.map((g) => (
            <nav key={g.group} className="mb-3" aria-label={g.group}>
              <div className="flex h-7 items-center px-2.5 text-[12px] font-medium text-muted-foreground max-xl:sr-only">{g.group}</div>
              {g.items.map((it) => (
                <NavLink key={it.to} to={it.to} title={it.label} className="nav-item max-xl:justify-center max-xl:px-0" aria-current={(it.to === '/briefs' ? inBriefs : location.pathname.startsWith(it.to)) ? 'page' : undefined}>
                  <it.icon className="size-4 flex-none" /><span className="max-xl:sr-only">{it.label}</span>
                </NavLink>
              ))}
            </nav>
          ))}
          <div className="mt-auto flex items-center gap-2 px-2.5 pt-2 text-[12px] text-muted-foreground"><span className="size-1.5 flex-none rounded-full bg-good" /><span className="max-xl:sr-only">Self-hosted {__APP_VERSION__}</span></div>
        </aside>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 pb-2 pr-2 outline-none"><Outlet /></main>
        <BudgetAsk />
      </div>
    </div>
  )
}
