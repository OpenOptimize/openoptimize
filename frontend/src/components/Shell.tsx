import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useMatch, useNavigate, useSearchParams } from 'react-router'
import { Bell, BookOpen, Bot, ChartLine, ChartNoAxesColumn, Check, ChevronsUpDown, CircleHelp, ClipboardList, FileSearch, FileText, Folders, Gauge, Globe, History, Inbox, LayoutDashboard, LayoutGrid, Lightbulb, Link2, LogOut, type LucideIcon, Menu, PanelLeft, PanelLeftClose, PanelLeftOpen, Plus, ScanSearch, Search, Settings, UserRound } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'
import { BudgetAsk } from './BudgetAsk'
import { SiteIcons, SiteMark } from './SiteIcon'
import { pressing, useCounts, useLoadCounts } from '@/lib/alerts'
import { initials } from '@/lib/format'
import { MAC, useFocusing } from '@/lib/focus'
import { useLook } from '@/lib/look'
import { MENU_OPENED, useNarrow } from '@/lib/page'
import { useRememberedOpen } from '@/lib/remember'
import { roleLabel, type Action } from '@/lib/roles'
import { useSession } from '@/lib/session'
import { siteFor, useLoadSites, useSites } from '@/lib/sites'
import { LOOP_SMALL } from '@/brand/loop'

export const DOCS = 'https://github.com/OpenOptimize/openoptimize/blob/main/docs/methodology/README.md'
export const GUIDE = 'https://docs.openoptimize.io/'

// Only what exists. Later tools get a place here when they are built, not before.
// Each item shows only to a role that can use it (decision 0051); a guest sees their briefs.
type Group = { group: string; items: { to: string; label: string; icon: typeof FileText; need: Action; guest?: boolean }[] }
const menu: Group[] = [
  { group: 'Content', items: [
    { to: '/briefs', label: 'Briefs', icon: FileText, need: 'see' },
    { to: '/my-briefs', label: 'My briefs', icon: Inbox, need: 'see', guest: true },
    { to: '/links', label: 'Shared links', icon: Link2, need: 'change' },
    // Read by anyone who reads briefs, so it sits with them rather than under the help icon.
    { to: '/how-scores-work', label: 'How scores work', icon: BookOpen, need: 'see_all' },
  ] },
  { group: 'Workspace', items: [
    // Only for those who can change something there (Settings.tsx); people, the API and usage are its sections.
    { to: '/settings', label: 'Settings', icon: Settings, need: 'manage' },
  ] },
]

/** The name alone. Its O is the loop, so the loop is never set beside it. */
/** The name with its loop. Everything in it is sized from the text, so one number scales the lot. */
/** `mark` keeps the highlighted loop alone, for a phone's app bar. */
export function Logo({ size = 17, mark = false }: { size?: number; mark?: boolean }) {
  return (
    <span role="img" aria-label="OpenOptimize" className="whitespace-nowrap font-bold tracking-[-0.025em]" style={{ fontFamily: 'var(--font-display)', fontSize: size }}>
      <span className={`inline-block -rotate-[1.6deg] rounded-[0.14em_0.3em_0.2em_0.26em] bg-(--hl) pl-[0.16em] pr-[0.14em] leading-[1.1] text-(--hl-ink) ${mark ? '' : '-ml-[0.16em]'}`}>
        <svg viewBox="0 0 32 32" aria-hidden className="-ml-[0.07em] -mr-[0.1em] inline-block size-[0.94em] overflow-visible align-[-0.15em]"><path d={LOOP_SMALL} fill="currentColor" /></svg>{!mark && 'pen'}
      </span>{!mark && 'Optimize'}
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
        // The header may be hidden while someone writes (lib/writing.ts), and a hidden field takes no focus.
        delete document.documentElement.dataset.writing
        input.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  const phone = useNarrow(640)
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
        placeholder={phone ? 'Search briefs' : 'Search briefs and keywords'}
        aria-label="Search briefs and keywords"
        className="min-w-0 flex-1 text-ellipsis bg-transparent text-foreground outline-none placeholder:text-muted-foreground"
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

/** The screens a site has. Only what exists, as above. */
const siteScreens: { path: string; label: string; icon: LucideIcon; needs?: Action }[] = [
  { path: 'overview', label: 'Overview', icon: LayoutDashboard },
  { path: 'opportunities', label: 'Opportunities', icon: Lightbulb, needs: 'manage' },
  { path: 'pages', label: 'Pages', icon: Globe },
  { path: 'groups', label: 'Groups', icon: Folders },
  { path: 'reports', label: 'Reports', icon: ClipboardList, needs: 'manage' },
  { path: 'changes', label: 'Changes', icon: History },
  { path: 'alerts', label: 'Alerts', icon: Bell, needs: 'manage' },
  { path: 'search-console', label: 'Search Console', icon: ChartLine, needs: 'manage' },
  { path: 'analytics', label: 'Analytics', icon: ChartNoAxesColumn, needs: 'manage' },
  { path: 'bing', label: 'Bing', icon: ScanSearch, needs: 'manage' },
  { path: 'crawlers', label: 'Crawlers', icon: Bot, needs: 'manage' },
  { path: 'indexing', label: 'Indexing', icon: FileSearch, needs: 'manage' },
  { path: 'web-vitals', label: 'Core Web Vitals', icon: Gauge, needs: 'manage' },
]

/** How many wait for someone. Seen only: the name of what it is in says it in words, as a lone number means nothing. */
function Waiting({ n, hide = '' }: { n: number; hide?: string }) {
  return n > 0 && <span aria-hidden className={`ml-auto text-[12px] tabular-nums text-muted-foreground ${hide}`}>{n > 99 ? '99+' : n}</span>
}
const withOpen = (name: string, n: number) => (n > 0 ? `${name}, ${n} open` : name)

/** The site's name heads its screens and is how to change to another. With no site there is only a way to add one. */
function SiteMenu({ hide, item, onPick }: { hide: string; item: string; onPick?: () => void }) {
  const { can } = useSession()
  const { sites } = useSites()
  const counts = useCounts()
  const navigate = useNavigate()
  const location = useLocation()
  const at = useMatch('/sites/:id/*')
  const [open, setOpen] = useState(false)
  if (!sites) return null
  const site = siteFor(sites, at?.params.id)
  const add = '/settings/sites?add='
  if (!site) {
    if (!can('manage')) return null
    return (
      <nav className="mb-3" aria-label="Site">
        <NavLink to={add} title="Add site" onClick={onPick} aria-current={undefined} className={`nav-item ${item}`}><Globe className="size-4 flex-none" /><span className={hide}>Add site</span></NavLink>
      </nav>
    )
  }
  const go = (to: string) => {
    setOpen(false)
    onPick?.()
    navigate(to)
  }
  const alerts = pressing(counts?.[site.id])
  const everywhere = sites.reduce((n, s) => n + pressing(counts?.[s.id]), 0)
  // Another site opens on the screen being looked at.
  const screen = siteScreens.find((s) => s.path === at?.params['*']?.split('/')[0])?.path ?? 'overview'
  return (
    <nav className="mb-3" aria-label={site.name}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger render={<button aria-label={`Site: ${site.name}. Change site`} title={site.name} className={`mb-0.5 flex h-9 w-full items-center gap-2 rounded-lg px-2 text-left font-semibold hover:bg-accent ${item}`} />}>
          <SiteMark site={site} />
          <span className={`min-w-0 truncate ${hide}`}>{site.name}</span>
          <ChevronsUpDown aria-hidden className={`ml-auto size-3.5 flex-none text-muted-foreground ${hide === 'sr-only' ? 'hidden' : hide ? 'max-xl:hidden' : ''}`} />
        </PopoverTrigger>
        <PopoverContent align="start" className="w-60 gap-0 p-1 text-[13.5px]">
          {sites.map((s) => (
            <button key={s.id} className="nav-item flex-none max-sm:h-10" aria-current={s.id === site.id ? 'true' : undefined} onClick={() => go(`/sites/${s.id}/${screen}`)}>
              <SiteMark site={s} size={18} /><span className="min-w-0 truncate">{s.name}</span>{s.id === site.id && <Check aria-hidden className="ml-auto size-3.5 flex-none" />}
            </button>
          ))}
          {sites.length > 1 && <button className="nav-item flex-none max-sm:h-10" onClick={() => go('/sites')}><LayoutGrid className="size-[18px]" />All sites</button>}
          {sites.length > 1 && can('manage') && <button className="nav-item flex-none max-sm:h-10" aria-label={withOpen('Alerts for all sites', everywhere)} onClick={() => go('/alerts')}><Bell className="size-[18px]" />Alerts for all sites<Waiting n={everywhere} /></button>}
          {can('manage') && <button className="nav-item flex-none max-sm:h-10" onClick={() => go(add)}><Plus className="size-[18px]" />Add site</button>}
        </PopoverContent>
      </Popover>
      {siteScreens.filter((s) => !s.needs || can(s.needs)).map((s) => {
        const to = `/sites/${site.id}/${s.path}`
        return <NavLink key={s.path} to={to} title={s.label} onClick={onPick} className={`nav-item ${item}`} aria-current={location.pathname === to || location.pathname.startsWith(`${to}/`) ? 'page' : undefined} aria-label={s.path === 'alerts' ? withOpen(s.label, alerts) : undefined}>
          <span className="relative flex-none"><s.icon className="size-4" />{s.path === 'alerts' && alerts > 0 && hide !== '' && <span aria-hidden className={`absolute -right-1 -top-1 size-2 rounded-full bg-over ${hide === 'sr-only' ? '' : 'xl:hidden'}`} />}</span>
          <span className={hide}>{s.label}</span>{s.path === 'alerts' && <Waiting n={alerts} hide={hide} />}
        </NavLink>
      })}
    </nav>
  )
}

/**
 * The New brief button, the menu's groups and the version line. `labels` says when the labels show:
 * from 1280 px up (the full menu, a rail of icons below it), always (the phone's drawer), or never
 * (the rail, collapsed by hand on a wide window).
 */
function MenuItems({ groups, labels, onPick }: { groups: Group[]; labels: 'wide' | 'always' | 'never'; onPick?: () => void }) {
  const navigate = useNavigate()
  const location = useLocation()
  const { can } = useSession()
  const inBriefs = location.pathname.startsWith('/briefs')
  const rail = labels !== 'always'
  const hide = labels === 'never' ? 'sr-only' : rail ? 'max-xl:sr-only' : ''
  const iconOnly = labels === 'never' ? 'justify-center px-0' : 'max-xl:justify-center max-xl:px-0'
  // Between the work and the workspace's settings.
  const site = can('see_all') ? <SiteMenu hide={hide} item={rail ? iconOnly : 'max-sm:h-10'} onPick={onPick} /> : null
  return (
    <>
      {can('change') && <button onClick={() => { onPick?.(); navigate('/briefs/new') }} title="New brief" className="mb-3 flex h-9 flex-none items-center justify-center gap-2 rounded-[10px] bg-primary font-semibold text-primary-foreground hover:opacity-90"><Plus className="size-4" /><span className={hide}>New brief</span></button>}
      {groups.map((g) => (
        <Fragment key={g.group}>
        {g.group === 'Workspace' && site}
        <nav className="mb-3" aria-label={g.group}>
          <div className={`flex h-7 items-center px-2.5 text-[12px] font-medium text-muted-foreground ${hide}`}>{g.group}</div>
          {g.items.map((it) => (
            <NavLink key={it.to} to={it.to} title={it.label} onClick={onPick} className={`nav-item ${rail ? iconOnly : 'max-sm:h-10'}`} aria-current={(it.to === '/briefs' ? inBriefs : location.pathname.startsWith(it.to)) ? 'page' : undefined}>
              <it.icon className="size-4 flex-none" /><span className={hide}>{it.label}</span>
            </NavLink>
          ))}
        </nav>
        </Fragment>
      ))}
      {!groups.some((g) => g.group === 'Workspace') && site}
      <div className="mt-auto flex items-center gap-2 px-2.5 pt-2 text-[12px] text-muted-foreground"><span className="size-1.5 flex-none rounded-full bg-good" /><span className={hide}>Self-hosted {__APP_VERSION__}</span></div>
    </>
  )
}

/**
 * Under 640 px the menu leaves the screen and opens from the app bar as a drawer, built like the
 * brief's (decision 0025): it takes focus, closes on Escape, a tap outside or a choice, and hands
 * focus back to the Menu button. Not a modal, so focus is not trapped: moving it elsewhere closes
 * the drawer and leaves it there.
 */
function MenuDrawer({ groups, opener, onClose }: { groups: Group[]; opener: React.RefObject<HTMLButtonElement | null>; onClose: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  const self = useRef<HTMLElement>(null)
  const close = () => {
    onClose()
    requestAnimationFrame(() => opener.current?.focus())
  }
  const latest = useRef(close)
  latest.current = close
  const onLeave = useRef(onClose)
  onLeave.current = onClose
  useEffect(() => {
    closer.current?.focus()
    // Heard on the window, not the drawer: focus is free to leave it, or to rest on nothing in it.
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !e.defaultPrevented) latest.current()
    }
    // Focus moved by keyboard to something outside it, which the drawer would hide: it steps
    // aside and leaves focus where the person put it.
    const onFocus = (e: FocusEvent) => {
      if (e.target instanceof Node && !self.current?.contains(e.target)) onLeave.current()
    }
    window.addEventListener('keydown', onKey)
    document.addEventListener('focusin', onFocus)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.removeEventListener('focusin', onFocus)
    }
  }, [])
  // Taken away with focus in it (the window grew past a phone's width): focus goes to the screen's
  // content rather than nowhere. Before the drawer leaves the page, while focus can still be seen in it.
  useLayoutEffect(() => {
    const node = self.current
    return () => {
      if (!node?.contains(document.activeElement)) return
      requestAnimationFrame(() => {
        if (!document.activeElement || document.activeElement === document.body) document.getElementById('main')?.focus()
      })
    }
  }, [])
  return (
    <>
      <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden="true" />
      <aside
        ref={self}
        id="menu-drawer"
        aria-label="Menu"
        className="drawer-left fixed inset-y-0 left-0 z-40 flex w-[min(264px,calc(100vw-48px))] flex-col overflow-y-auto bg-background px-3 pb-3"
      >
        <div className="-ml-1 flex h-[52px] flex-none items-center gap-1">
          <button ref={closer} aria-label="Close menu" title="Close menu" aria-expanded={true} aria-controls="menu-drawer" className="tool tool-touch flex-none" onClick={close}><PanelLeft className="size-[18px]" /></button>
          <span className="px-1"><Logo /></span>
        </div>
        <MenuItems groups={groups} labels="always" onPick={close} />
      </aside>
    </>
  )
}

export function Shell() {
  const location = useLocation()
  const { can, workspace } = useSession()
  useLoadSites(workspace.id, can('see_all'))
  useLoadCounts(workspace.id, can('manage'))
  const { sites } = useSites()
  const groups = menu
    .map((g) => ({ ...g, items: g.items.filter((it) => can(it.need) && (!it.guest || workspace.role === 'guest')) }))
    .filter((g) => g.items.length > 0)
  const phone = useNarrow(640)
  // The editor in focus mode: the app bar and the menu step back, and the page has the window.
  const focusing = useFocusing()
  const [drawer, setDrawer] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  // From 1280 px up the full menu can be folded to the rail by hand, and stays so in this browser.
  const wide = !useNarrow(1280)
  const [full, setFull] = useRememberedOpen('openoptimize.menu', true)
  const collapsed = wide && !full
  const toggle = useRef(() => {})
  toggle.current = () => setFull(!full)
  useEffect(() => {
    // In focus mode the menu is not on the screen, so there is nothing to fold.
    if (!wide || focusing) return
    const onKey = (e: KeyboardEvent) => {
      // ⌘\ on a Mac, Ctrl+\ elsewhere. The editor has nothing on these keys; with Shift they are focus mode's.
      const mod = MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey
      // By the character the layout gives (a UK keyboard's # sits where a US one has \\); by the key only
      // when no character comes with it.
      const backslash = e.key === '\\' || (e.key.length !== 1 && (e.code === 'Backslash' || e.code === 'IntlBackslash'))
      if (!mod || e.shiftKey || e.altKey || !backslash || e.defaultPrevented) return
      e.preventDefault()
      // Held down, it changes once, not with every repeat.
      if (!e.repeat) toggle.current()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [wide, focusing])
  // The window narrowed past 1280 px while the button had focus: it goes, and focus moves to the menu.
  const toggleFocused = useRef(false)
  useEffect(() => {
    if (wide || !toggleFocused.current) return
    toggleFocused.current = false
    if (!document.activeElement || document.activeElement === document.body) document.querySelector<HTMLElement>('#menu a, #menu button')?.focus()
  }, [wide])
  // A drawer left open at a phone width has no place once the window is wider, nor on another screen.
  useEffect(() => {
    setDrawer(false)
  }, [phone, location.pathname, focusing])
  return (
    <SiteIcons from={sites?.length ? '/site-icons' : ''} sites={sites?.map((s) => s.home).join(' ')}><div className="flex h-full flex-col text-[13.5px]">
      <a href="#main" className="skip-link">Skip to content</a>
      {!focusing && <header data-frame className="flex h-[52px] flex-none items-center gap-2 px-3 max-sm:gap-1.5 max-sm:px-2">
        {phone && <button ref={opener} aria-label="Menu" title="Menu" aria-expanded={drawer} aria-controls={drawer ? 'menu-drawer' : undefined} className="tool tool-touch flex-none" onClick={() => { window.dispatchEvent(new Event(MENU_OPENED)); setDrawer(true) }}><Menu className="size-[18px]" /></button>}
        <NavLink to="/briefs" aria-label="OpenOptimize: briefs" className="flex h-9 w-[220px] flex-none items-center rounded-lg px-2 hover:bg-accent max-xl:w-auto max-sm:px-1"><Logo mark={phone} /></NavLink>
        <BriefSearch />
        <div className="flex w-[220px] flex-none items-center justify-end gap-1 max-xl:w-auto">
          <a href={GUIDE} target="_blank" rel="noreferrer" aria-label="User guide" title="User guide" className="grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"><CircleHelp className="size-[18px]" /></a>
          <Account />
        </div>
      </header>}
      <div className="flex min-h-0 flex-1">
        {/* Below 1280px the menu is a rail of icons, so the writing page keeps its width. Under 640px it is a drawer. */}
        {!phone && !focusing && (
          <aside id="menu" data-frame className={`flex flex-none flex-col overflow-y-auto pb-3 xl:transition-[width] xl:duration-150 ${collapsed ? 'w-[56px] px-2' : 'w-[232px] px-3 max-xl:w-[56px] max-xl:px-2'}`}>
            <MenuItems groups={groups} labels={collapsed ? 'never' : 'wide'} />
            {wide && (
              <button
                type="button"
                aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
                title={`${collapsed ? 'Expand menu' : 'Collapse menu'} (${MAC ? '⌘' : 'Ctrl+'}\\)`}
                aria-expanded={!collapsed}
                aria-controls="menu"
                className={`tool mt-2 flex-none ${collapsed ? 'self-center' : 'ml-1'}`}
                onClick={() => setFull(!full)}
                onFocus={() => { toggleFocused.current = true }}
                onBlur={() => { toggleFocused.current = false }}
              >
                {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
              </button>
            )}
          </aside>
        )}
        {phone && drawer && !focusing && <MenuDrawer groups={groups} opener={opener} onClose={() => setDrawer(false)} />}
        <main id="main" tabIndex={-1} data-frame-main className={`min-w-0 flex-1 outline-none ${focusing ? 'p-2' : 'pb-2 pr-2 max-sm:pl-2'}`}><Outlet /></main>
        <BudgetAsk />
      </div>
    </div></SiteIcons>
  )
}
