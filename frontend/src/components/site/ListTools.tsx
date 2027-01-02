// What stands over a long list. On a small screen the card itself scrolls, and the heading and most of the
// tools go with it: only search and the filters stay. All in CSS, so a keyboard that makes the window
// shorter never draws the field being typed in again.
import { useRef, type FocusEvent, type ReactNode } from 'react'

/** The card that holds the heading, the tools and the list. */
export const listCard = 'list-card card flex h-full flex-col overflow-hidden small:relative small:block small:overflow-y-auto'
/** Around the list. At least a screen high when small, so there is always enough to scroll the heading away. */
export const listBody = 'flex min-h-0 flex-1 small:block small:min-h-full'
export const listScroll = 'more-aside relative min-w-0 flex-1 overflow-auto small:overflow-visible small:[mask-image:none]'

const edge = 'small:px-6 max-sm:px-4!'
const row = 'small:flex small:flex-wrap small:items-center small:gap-2'

/** `find` is search and the filters, `picked` what can be done with the rows ticked, in place of the tools. */
export function ListTools({ notices, before, find, children, picked, after }: { notices?: ReactNode; before?: ReactNode; find: ReactNode; children?: ReactNode; picked?: ReactNode; after?: ReactNode }) {
  const all = useRef<HTMLDivElement>(null)
  // Searching on a phone: the list moves up under the field, so what is found shows over the keyboard.
  const makeRoom = (e: FocusEvent<HTMLElement>) => {
    // React also sends the focus of fields in the Filters popover here, though it is drawn elsewhere.
    if (!e.currentTarget.contains(e.target)) return
    const list = all.current?.nextElementSibling
    const card = e.currentTarget.offsetParent
    if (!(e.target instanceof HTMLInputElement) || !(list instanceof HTMLElement) || getComputedStyle(e.currentTarget).position !== 'sticky') return
    card?.scrollTo({ top: list.offsetTop - e.currentTarget.offsetHeight })
  }
  const stuck = `contents small:sticky small:top-0 small:z-20 small:bg-panel small:py-2 small:shadow-[inset_1px_0_var(--border),inset_-1px_0_var(--border)] ${row} ${edge}`
  return (
    <div ref={all} className="flex flex-none flex-col gap-3 px-6 pb-3 max-sm:px-4 small:contents">
      <div className={`flex flex-col gap-3 empty:hidden small:pb-3 ${edge}`}>{notices}</div>
      {(picked || find) && <div className="flex min-h-8 flex-wrap items-center gap-2 small:contents">
        {picked ? <div className={stuck}>{picked}</div> : (
          <>
            {before && <div className={`contents small:pb-1 ${row} ${edge}`}>{before}</div>}
            <div className={stuck} onFocus={makeRoom}>{find}</div>
            <div className={`contents small:pb-3 small:pt-1 small:empty:hidden ${row} ${edge}`}>{children}</div>
          </>
        )}
      </div>}
      <div className={`flex flex-col gap-3 empty:hidden small:pb-3 ${edge}`}>{after}</div>
    </div>
  )
}
