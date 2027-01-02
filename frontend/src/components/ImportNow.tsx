import { Download } from 'lucide-react'
import { useState } from 'react'
import { failed } from '@/components/bing'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import type { SiteSearch } from '@/lib/types'

/** Asks for new figures from the screen that shows them, as the site's settings do. */
export function useImport(path: string, body: object, search: SiteSearch | undefined, reload: () => Promise<unknown> | void) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const start = async () => {
    setBusy(true)
    setProblem('')
    try {
      await api.post(path, body)
      await reload()
    } catch (e) {
      setProblem(failed(e))
    }
    setBusy(false)
  }
  const shown = !!search && search.state !== 'connect'
  const going = busy || !!search?.importing || !!search?.updating
  return {
    button: shown && (
      // Still there while it runs, so focus isn't lost.
      <button type="button" className="btn flex items-center gap-1.5 aria-disabled:opacity-50 max-sm:h-10" aria-disabled={going} onClick={() => { if (!going) void start() }}>
        <Download aria-hidden className="size-3.5" /> {going ? 'Importing…' : 'Import'}
      </button>
    ),
    problem: problem && <div className="px-6 pb-3 max-sm:px-4"><Notice tone="over">{problem}</Notice></div>,
  }
}
