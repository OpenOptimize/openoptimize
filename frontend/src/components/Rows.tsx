// A list whose rows are one line of columns where there is room, and two or three lines where there isn't,
// so nothing in a row is ever out of sight to the side. It goes by the room the list itself has, not the
// window's, as the menus beside it take up different amounts.
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'

/** `room` is the least width, in pixels, at which every column still reads. */
export function Rows({ label, room, className = '', children }: { label: string; room: number; className?: string; children: ReactNode }) {
  const inner = useRef<HTMLDivElement>(null)
  const [narrow, setNarrow] = useState(false)
  useLayoutEffect(() => {
    const el = inner.current
    if (!el) return
    // No width at all means it isn't laid out, which says nothing about the room.
    const measure = () => setNarrow(el.clientWidth > 0 && el.clientWidth < room)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const watch = new ResizeObserver(measure)
    watch.observe(el)
    return () => watch.disconnect()
  }, [room])
  return (
    <div tabIndex={0} role="region" aria-label={label} className={`outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring ${className}`}>
      <div ref={inner} data-narrow={narrow || undefined}>{children}</div>
    </div>
  )
}

/** The name of each column. A narrow row says what its parts are itself, with `Label`. */
export function Heads({ className = '', children }: { className?: string; children: ReactNode }) {
  return <div className={`flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground narrow:hidden ${className}`}>{children}</div>
}

/** In order: what the row is, then its main figure if it has one, then `Details` and `Actions`. */
export function Row({ className = '', onClick, children }: { className?: string; onClick?: () => void; children: ReactNode }) {
  const look = `relative flex min-h-12 w-full items-center gap-4 rounded-[10px] px-3 text-left hover:bg-muted narrow:flex-wrap narrow:gap-x-3 narrow:gap-y-1 narrow:py-2.5 ${className}`
  const parts = <>{children}<span aria-hidden className="hidden h-0 basis-full narrow:order-1 narrow:block" /></>
  return onClick ? <button type="button" onClick={onClick} className={look}>{parts}</button> : <div className={look}>{parts}</div>
}

/** Columns, or the line under the name. */
export function Details({ children }: { children: ReactNode }) {
  return <span className="contents narrow:order-2 narrow:flex narrow:min-w-0 narrow:flex-[1_1_8rem] narrow:flex-wrap narrow:items-center narrow:gap-x-2 narrow:gap-y-1 narrow:*:w-auto narrow:*:max-w-full narrow:*:text-left">{children}</span>
}

export function Actions({ className = '', children }: { className?: string; children: ReactNode }) {
  return <span className={`order-4 flex flex-none items-center justify-end narrow:order-3 narrow:ml-auto narrow:w-auto narrow:*:h-10 ${className}`}>{children}</span>
}

/** What a part is, for a row with no headings above it. */
export function Label({ children }: { children: ReactNode }) {
  return <span className="hidden narrow:inline">{children}</span>
}
