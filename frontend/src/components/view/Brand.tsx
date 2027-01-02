// Whose link or report it is, as they set it (decision 0235).
import type { CSSProperties, ReactNode } from 'react'
import { PANELS, readable } from '@/lib/contrast'
import type { Brand } from '@/lib/types'

/** Everything inside uses their color, each theme with one that can be read on it. */
export function Branded({ brand, children }: { brand: Brand | null; children: ReactNode }) {
  if (!brand?.accent) return <>{children}</>
  const style = { '--accent-on-light': readable(brand.accent, PANELS.light), '--accent-on-dark': readable(brand.accent, PANELS.dark) } as CSSProperties
  return <div className="branded contents" style={style}>{children}</div>
}

/** Their logo, or their name, and a line of their color under it. */
export function BrandHead({ brand }: { brand: Brand | null }) {
  if (!brand || !(brand.logo || brand.name)) return brand?.accent ? <div aria-hidden className="h-1 w-12 flex-none rounded-full bg-(--brand)" /> : null
  return (
    <div className={`flex min-h-8 flex-none items-center gap-3 ${brand.accent ? 'border-b-2 border-(--brand) pb-3' : ''}`}>
      {brand.logo && <img src={brand.logo} alt={brand.name || 'Logo'} data-logo={brand.logo_light ? 'light' : 'dark'} className="brand-logo h-8 max-w-[180px] object-contain object-left" />}
      {brand.name && <span aria-hidden={!!brand.logo} className="truncate font-semibold">{brand.name}</span>}
    </div>
  )
}
