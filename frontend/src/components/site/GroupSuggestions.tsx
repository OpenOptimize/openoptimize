// Groups a site might want, by fixed rules (docs/decisions/0165). Each opens as a new group to check and save.
import { api } from '@/lib/api'
import { plural, shortAddress } from '@/lib/sites'
import type { GroupKind, GroupSuggestion, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { blank, type Draft } from './GroupDialog'

/** `made` goes up with each group saved, so that one isn't suggested again. */
export function GroupSuggestions({ site, kind, made, unknown, unasked = false, look }: { site: Site; kind: GroupKind; made: number; /** Without figures to look in. */ unknown: boolean; /** Nobody asked for them, so with none to suggest there is no card. */ unasked?: boolean; look: (draft: Draft) => void }) {
  const { data, error, fresh, reload } = useLoad(() => api.get<GroupSuggestion[]>(`/sites/${site.id}/groups/suggestions?kind=${kind}`), [site.id, kind, made])
  const page = kind === 'page'
  if (unasked && !error && fresh && data?.length === 0 && (page || !unknown)) return null
  return (
    <section aria-label="Suggested groups" className="rounded-[10px] border">
      <h2 className="border-b px-4 py-2.5 font-medium" title={page ? 'Folders with five pages or more' : 'Words in five searches or more that lead to the same pages, from the last 28 days'}>Suggested</h2>
      {error ? <p className="flex flex-wrap items-center gap-2 px-4 py-3 text-over">{error.message}<button className="btn" onClick={() => void reload()}>Try again</button></p>
        : !data || !fresh ? <p className="px-4 py-3 text-muted-foreground">Looking…</p>
          : data.length === 0 ? <p className="px-4 py-3 text-muted-foreground">{page ? 'No folders to suggest.' : unknown ? 'These come from Search Console figures, and there are none yet.' : 'No words to suggest.'}</p>
            : (
              <ul className="divide-y">
                {data.map((s) => (
                  <li key={s.rules} className="flex items-center gap-3 px-4 py-2.5">
                    <span className="min-w-0 flex-1">
                      <span className="flex items-baseline gap-2"><span className="truncate font-medium">{s.name}</span><span className="flex-none text-[12.5px] tabular-nums text-muted-foreground">{page ? plural(s.count, 'page') : plural(s.count, 'search', 'searches')}</span></span>
                      <span className="block truncate text-[12.5px] text-muted-foreground">{s.examples.map((e) => (page ? shortAddress(e, site.home) : e)).join(', ')}</span>
                    </span>
                    <button className="btn flex-none max-sm:h-10" aria-label={`Preview ${s.name}`} onClick={() => look({ ...blank(kind), name: s.name, rules: s.rules })}>Preview</button>
                  </li>
                ))}
              </ul>
            )}
    </section>
  )
}
