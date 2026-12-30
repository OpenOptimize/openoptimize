import { createContext, useContext, useState } from 'react'
import { Ellipsis } from 'lucide-react'
import { copyText } from '@/lib/clipboard'
import { download } from '@/lib/export'
import { shortDate } from '@/lib/format'
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover'

/** The brief as Markdown with its file name, as the screen stands when asked. */
export type MakeBrief = () => Promise<{ name: string; markdown: string }>

// The More menu is made by the screen around the editor; only the editor has the words on screen.
export const BriefExportContext = createContext<MakeBrief | null>(null)

/** "Copy brief" and "Download brief", for any menu inside the editor. */
export function BriefExportItems({ itemClass = 'nav-item' }: { itemClass?: string }) {
  const make = useContext(BriefExportContext)
  const [done, setDone] = useState<'copied' | 'downloaded' | 'failed' | null>(null)
  if (!make) return null
  const copy = async () => {
    // Cleared first, so a second copy is announced too.
    setDone(null)
    try {
      setDone((await copyText((await make()).markdown)) ? 'copied' : 'failed')
    } catch {
      setDone('failed')
    }
  }
  const save = async () => {
    setDone(null)
    try {
      const { name, markdown } = await make()
      download(name, markdown, 'text/markdown')
      setDone('downloaded')
    } catch {
      setDone('failed')
    }
  }
  return (
    <div className="grid gap-1.5">
      <button type="button" className={itemClass} onClick={() => void copy()}>{done === 'copied' ? 'Copied' : 'Copy brief'}</button>
      <button type="button" className={itemClass} onClick={() => void save()}>Download brief (.md)</button>
      {done === 'failed' && <p className="px-2.5 py-1 text-[12.5px] text-over" role="alert">That did not work. Try again.</p>}
      <span className="sr-only" role="status">{done === 'copied' ? 'Brief copied' : done === 'downloaded' ? 'Brief downloaded' : ''}</span>
    </div>
  )
}

/** The More menu for people who can only take the brief away: guests, viewers and share links. */
export function BriefMore({ built }: { built: string }) {
  return (
    <Popover>
      <PopoverTrigger render={<button aria-label="More" title="More" className="grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground" />}><Ellipsis className="size-[18px]" /></PopoverTrigger>
      <PopoverContent align="end" className="w-60 gap-0.5 p-1.5 text-[13.5px]">
        <BriefExportItems />
        <div className="flex items-center justify-between px-2.5 py-1.5"><span>Brief built</span><span>{shortDate(built)}</span></div>
      </PopoverContent>
    </Popover>
  )
}
