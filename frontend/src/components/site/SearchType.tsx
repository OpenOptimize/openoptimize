import { useState } from 'react'
import { Check, ChevronDown, CornerDownRight } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { TYPES } from '@/lib/sites'
import type { Performance, SearchType } from '@/lib/types'

/** Generative AI sits under the type it is a part of, so nobody adds the two up. */
export function SearchTypePick({ types, value, set }: { types: Performance['types']; value: SearchType; set: (type: SearchType) => void }) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<button aria-label={`Search type: ${TYPES[value].name}`} className="flex h-8 items-center gap-2 rounded-lg border px-2.5 text-foreground max-sm:h-10 max-sm:w-full" />}>
        <span className="flex-1 truncate text-left">{TYPES[value].name}</span>
        <ChevronDown aria-hidden className="size-3.5 flex-none text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-60 gap-0 p-1 text-[13.5px]">
        <div role="group" aria-label="Search type">
          {types.map(({ id, part_of }) => (
            <button key={id} aria-pressed={id === value} aria-label={TYPES[id].name} className={`nav-item max-sm:h-10! ${id === value ? 'text-foreground!' : ''}`} onClick={() => { set(id); setOpen(false) }}>
              {part_of && <CornerDownRight aria-hidden className="ml-1.5 size-3.5 flex-none" />}
              <span className="flex-1">{TYPES[id].short}</span>
              {id === value && <Check aria-hidden className="size-4 flex-none" />}
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}
