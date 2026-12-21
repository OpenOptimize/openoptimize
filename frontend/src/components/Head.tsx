import type { ReactNode } from 'react'
import { useTitle } from '@/lib/page'

export function Head({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) {
  useTitle(title)
  return (
    <div className="flex flex-none items-start gap-4 px-6 pb-4 pt-5 max-sm:flex-wrap max-sm:gap-3 max-sm:px-4 max-sm:pt-4">
      <div className="min-w-0 max-sm:basis-full">
        <h1 className="text-[20px] font-bold tracking-[-0.02em]">{title}</h1>
        {sub && <p className="mt-1 max-w-[640px] wrap-break-word text-muted-foreground">{sub}</p>}
      </div>
      {children && <div className="ml-auto flex flex-none items-center gap-2 max-sm:ml-0 max-sm:max-w-full max-sm:flex-wrap">{children}</div>}
    </div>
  )
}

export function Notice({ tone = 'low', children }: { tone?: 'low' | 'over'; children: ReactNode }) {
  const colours = tone === 'over' ? 'bg-(--over-bg) text-(--over-fg)' : 'bg-(--low-bg) text-(--low-fg)'
  // A problem interrupts; anything else waits its turn.
  return <div role={tone === 'over' ? 'alert' : 'status'} className={`rounded-[10px] px-3.5 py-2.5 ${colours}`}>{children}</div>
}
