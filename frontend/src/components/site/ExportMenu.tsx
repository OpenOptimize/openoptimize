// A list as a file: every row that matches, for a spreadsheet.
import { Download } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'

/** `path` is the list's own address without its ending, and `asked` what it is narrowed and sorted by. */
export const files = (path: string, asked: URLSearchParams | string): [string, string][] => {
  const all = new URLSearchParams(asked)
  // Every row, whichever page of them is on screen.
  all.delete('page')
  const end = all.size ? `?${all}` : ''
  return [['Excel', `/api${path}.xlsx${end}`], ['CSV', `/api${path}.csv${end}`]]
}

export function ExportMenu({ path, asked, className = '' }: { path: string; asked: URLSearchParams | string; className?: string }) {
  return (
    <Popover>
      <PopoverTrigger render={<button className={`btn max-sm:h-10 ${className}`} />}><Download aria-hidden className="size-3.5" />Export</PopoverTrigger>
      <PopoverContent align="end" className="w-40 gap-0 p-1 text-[13.5px]">
        {files(path, asked).map(([name, href]) => <a key={name} className="nav-item max-sm:h-10" href={href} download>{name}</a>)}
      </PopoverContent>
    </Popover>
  )
}
