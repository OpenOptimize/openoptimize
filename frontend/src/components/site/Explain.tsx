import type { ReactNode } from 'react'
import { Info } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'

/** What a word or number means, on pointing at it, pressing it or tapping it: a tooltip alone never opens on a phone. */
export function Explain({ of, children }: { of: string; children: ReactNode }) {
  return (
    <Popover>
      <PopoverTrigger openOnHover delay={150} aria-label={`What is ${of}?`} className="inline-grid size-6 flex-none place-items-center rounded-md text-muted-foreground hover:text-foreground max-sm:size-9"><Info aria-hidden className="size-3.5" /></PopoverTrigger>
      <PopoverContent side="top" className="w-72 gap-2 p-3 text-[13px]">{children}</PopoverContent>
    </Popover>
  )
}
