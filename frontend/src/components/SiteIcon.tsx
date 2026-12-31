// The small icon beside a website's name (docs/decisions/0098). The browser only ever asks this
// install for it, so no one outside learns who is looking.
import { createContext, useContext, useState, type ReactNode } from 'react'
import { api } from '@/lib/api'
import { hostOf, nextLook, siteLetters } from '@/lib/site-icons'
import { useLoad } from '@/lib/useLoad'

type Icons = { icons: Record<string, string>; waiting: boolean }

const NONE: Record<string, string> = {}
const Known = createContext(NONE)

/** Loads the icons of the sites listed inside it. `from` is what lists them; `sites` is what they
 * were read from, so a change to it asks again. Nothing is asked for while `from` is empty. A failure leaves the letters, and says nothing. */
export function SiteIcons({ from, sites = '', children }: { from: string; sites?: string; children: ReactNode }) {
  const asked = `${from} ${sites}`
  const [look, setLook] = useState({ asked: '', count: 0, waiting: false })
  const { data } = useLoad(async () => {
    const seen = (waiting: boolean) => setLook((l) => ({ asked, count: l.asked === asked ? l.count + 1 : 1, waiting }))
    if (!from) return { icons: NONE, waiting: false }
    try {
      const got = await api.get<Icons>(from)
      seen(got.waiting === true)
      return got
    } catch (error) {
      seen(false)
      throw error
    }
  }, [asked], look.asked === asked ? nextLook(look.waiting, look.count) : null)
  return <Known value={data?.icons ?? NONE}>{children}</Known>
}

/** A site's icon and what to do when it won't load, or nothing while there isn't one. */
export function useIcon(site: string) {
  const src = useContext(Known)[hostOf(site)]
  const [broken, setBroken] = useState<string>()
  return { src: src && src !== broken ? src : undefined, fail: () => setBroken(src) }
}

/** One of the workspace's own sites: its icon, or the first letter of the name it was given here. */
export function SiteMark({ site, size = 20, round = false }: { site: { name: string; home: string }; size?: number; round?: boolean }) {
  const { src, fail } = useIcon(site.home)
  return (
    <span aria-hidden className={`grid flex-none place-items-center overflow-hidden ${round ? 'rounded-full' : 'rounded-[5px]'} font-semibold ${src ? 'border bg-white' : 'bg-foreground text-background'}`} style={{ width: size, height: size, fontSize: size * 0.58 }}>
      {src ? <img src={src} alt="" className="object-contain" style={round ? { width: size * 0.64, height: size * 0.64 } : { width: size - 4, height: size - 4 }} onError={fail} /> : [...site.name.trim()][0]?.toUpperCase()}
    </span>
  )
}

/** A site's icon on a white tile, or two letters of its name. The tile is there from the start, so the
 * name never moves. Hidden from screen readers: the name is beside it. */
export function SiteIcon({ site, className = '' }: { site: string; className?: string }) {
  const { src: shown, fail } = useIcon(site)
  return (
    <span aria-hidden className={`inline-grid size-[18px] flex-none select-none place-items-center overflow-hidden rounded-sm border align-middle text-[9px] font-semibold leading-none ${shown ? 'bg-white' : 'bg-muted text-muted-foreground'} ${className}`}>
      {shown ? <img src={shown} alt="" className="size-3.5 object-contain" onError={fail} /> : siteLetters(site)}
    </span>
  )
}
