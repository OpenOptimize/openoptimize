// The small icon beside a website's name (docs/decisions/0098). The browser only ever asks this
// install for it, so no one outside learns who is looking.
import { createContext, useContext, useState, type ReactNode } from 'react'
import { api } from '@/lib/api'
import { hostOf, siteLetters } from '@/lib/site-icons'
import { useLoad } from '@/lib/useLoad'

type Icons = { icons: Record<string, string>; waiting: boolean }

const NONE: Record<string, string> = {}
const Known = createContext(NONE)

const EVERY = 2000
// The worker looks up a brief's sites within seconds. If it has not by then, letters will do until next time.
const LOOKS = 6

/** Loads the icons of the sites listed inside it. `from` is what lists them; `sites` is what they
 * were read from, so a change to it asks again. A failure leaves the letters, and says nothing. */
export function SiteIcons({ from, sites = '', children }: { from: string; sites?: string; children: ReactNode }) {
  const asked = `${from} ${sites}`
  const [look, setLook] = useState({ asked: '', count: 0, waiting: false })
  const { data } = useLoad(async () => {
    const seen = (waiting: boolean) => setLook((l) => ({ asked, count: l.asked === asked ? l.count + 1 : 1, waiting }))
    try {
      const got = await api.get<Icons>(from)
      seen(got.waiting === true)
      return got
    } catch (error) {
      seen(false)
      throw error
    }
  }, [asked], look.asked === asked && look.waiting && look.count < LOOKS ? EVERY : null)
  return <Known value={data?.icons ?? NONE}>{children}</Known>
}

/** A site's icon on a white tile, or two letters of its name. The tile is there from the start, so the
 * name never moves. Hidden from screen readers: the name is beside it. */
export function SiteIcon({ site, className = '' }: { site: string; className?: string }) {
  const src = useContext(Known)[hostOf(site)]
  const [broken, setBroken] = useState<string>()
  const shown = src && src !== broken
  return (
    <span aria-hidden className={`inline-grid size-[18px] flex-none select-none place-items-center overflow-hidden rounded-sm border align-middle text-[9px] font-semibold leading-none ${shown ? 'bg-white' : 'bg-muted text-muted-foreground'} ${className}`}>
      {shown ? <img src={src} alt="" className="size-3.5 object-contain" onError={() => setBroken(src)} /> : siteLetters(site)}
    </span>
  )
}
