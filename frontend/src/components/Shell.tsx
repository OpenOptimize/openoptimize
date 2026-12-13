import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate, useSearchParams } from 'react-router'
import { CircleHelp, FileText, Link2, LogOut, Plus, Search, SlidersHorizontal } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { initials } from '@/lib/format'
import { readLook, saveLook, type Look } from '@/lib/look'
import { useSession } from '@/lib/session'
import { LOOP_SMALL } from '@/brand/loop'

export const DOCS = 'https://github.com/OpenOptimize/openoptimize/blob/main/docs/methodology/README.md'

// Only what exists. Later tools get a place here when they are built, not before.
const menu = [
  { group: 'Content', items: [
    { to: '/briefs', label: 'Briefs', icon: FileText },
    { to: '/links', label: 'Shared links', icon: Link2 },
    { to: '/scoring', label: 'Scoring', icon: SlidersHorizontal },
  ] },
]

/** The name alone. Its O is the loop, so the loop is never set beside it. */
export function Logo() {
  return (
    <span role="img" aria-label="OpenOptimize" className="whitespace-nowrap text-[17px] font-bold tracking-[-0.025em]" style={{ fontFamily: 'var(--font-display)' }}>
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
    <label className="mx-auto flex h-9 w-[340px] items-center gap-2.5 rounded-full border bg-muted px-3.5 text-muted-foreground focus-within:text-foreground hover:text-foreground">
      <Search className="size-4 flex-none" />
      <input
        ref={input}
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          navigate(e.target.value ? `/briefs?q=${encodeURIComponent(e.target.value)}` : '/briefs', { replace: onList })
        }}
        placeholder="Search briefs and keywords"
        aria-label="Search briefs and keywords"
        className="min-w-0 flex-1 bg-transparent text-foreground outline-none placeholder:text-muted-foreground"
      />
      <kbd className="ml-auto">⌘K</kbd>
    </label>
  )
}

function Account() {
  const { user, workspace, signOut } = useSession()
  const [look, setLook] = useState<Look>(readLook)
  const change = (next: Look) => { setLook(next); saveLook(next) }
  return (
    <Popover>
      <PopoverTrigger render={<button aria-label="Account" className="ml-1 grid size-8 place-items-center rounded-full bg-accent text-[12px] font-semibold" />}>
        {initials(user.name || user.email)}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64 gap-3 p-3 text-[13.5px]">
        <div>
          <div className="font-semibold">{user.name || user.email}</div>
          <div className="text-muted-foreground">{user.email}</div>
          <div className="mt-0.5 text-[12.5px] text-muted-foreground">{workspace.name}</div>
        </div>
        <div className="flex items-center justify-between">
          <span>Theme</span>
          <div className="seg">
            <button aria-pressed={look.theme === 'dark'} onClick={() => change({ ...look, theme: 'dark' })}>Dark</button>
            <button aria-pressed={look.theme === 'light'} onClick={() => change({ ...look, theme: 'light' })}>Light</button>
          </div>
        </div>
        {look.theme === 'dark' && (
          <div className="flex items-center justify-between">
            <span>White writing page</span>
            <button role="switch" aria-checked={look.page === 'white'} aria-label="White writing page" className="toggle" onClick={() => change({ ...look, page: look.page === 'white' ? 'dark' : 'white' })} />
          </div>
        )}
        <button className="btn justify-center" onClick={() => void signOut()}><LogOut className="size-4" />Sign out</button>
      </PopoverContent>
    </Popover>
  )
}

export function Shell() {
  const navigate = useNavigate()
  const location = useLocation()
  const { meta } = useSession()
  const inBriefs = location.pathname.startsWith('/briefs')
  return (
    <div className="flex h-full flex-col text-[13.5px]">
      <header className="flex h-[52px] flex-none items-center px-3">
        <NavLink to="/briefs" className="flex h-9 w-[220px] items-center rounded-lg px-2 hover:bg-accent"><Logo /></NavLink>
        <BriefSearch />
        <div className="flex w-[220px] items-center justify-end gap-1">
          <a href={DOCS} target="_blank" rel="noreferrer" aria-label="How scoring works" title="How scoring works" className="grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"><CircleHelp className="size-[18px]" /></a>
          <Account />
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[232px] flex-none flex-col overflow-y-auto px-3 pb-3">
          <button onClick={() => navigate('/briefs/new')} className="mb-3 flex h-9 flex-none items-center justify-center gap-2 rounded-[10px] bg-primary font-semibold text-primary-foreground hover:opacity-90"><Plus className="size-4" />New brief</button>
          {menu.map((g) => (
            <nav key={g.group} className="mb-3" aria-label={g.group}>
              <div className="flex h-7 items-center px-2.5 text-[12px] font-medium text-muted-foreground">{g.group}</div>
              {g.items.map((it) => (
                <NavLink key={it.to} to={it.to} className="nav-item" aria-current={(it.to === '/briefs' ? inBriefs : location.pathname.startsWith(it.to)) ? 'page' : undefined}>
                  <it.icon className="size-4" />{it.label}
                </NavLink>
              ))}
            </nav>
          ))}
          <div className="mt-auto flex items-center gap-2 px-2.5 pt-2 text-[12px] text-muted-foreground"><span className="size-1.5 rounded-full bg-good" />Self-hosted{meta ? ` ${meta.builder}` : ''}</div>
        </aside>
        <main className="min-w-0 flex-1 pb-2 pr-2"><Outlet /></main>
      </div>
    </div>
  )
}
