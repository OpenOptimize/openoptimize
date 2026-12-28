import { Check, Plus } from 'lucide-react'

/** Google's related searches for the main keyword, to also cover with a click. Shows nothing when there are none left. */
export function RelatedSearches({ related, picked, onPick, busy, typing, onSearch }: { related: string[]; picked: string[]; onPick: (picked: string[]) => void; busy: boolean; /** An address is typed but not added yet: a search would lose it. */ typing: boolean; onSearch: () => void }) {
  if (!related.length) return null
  const flip = (keyword: string) => onPick(picked.includes(keyword) ? picked.filter((k) => k !== keyword) : [...picked, keyword])
  return (
    <section className="mt-6" aria-labelledby="related-title">
      <h2 id="related-title" className="font-semibold">Also cover related searches</h2>
      <p className="mt-0.5 text-[12.5px] text-muted-foreground">People also search for these. Each one you pick costs one more search and adds its results below. The searches already made are not paid for again.</p>
      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {related.map((keyword) => {
          const on = picked.includes(keyword)
          const Icon = on ? Check : Plus
          return (
            <button key={keyword} type="button" aria-pressed={on} disabled={busy} onClick={() => flip(keyword)} className={`btn h-auto! min-h-8 max-w-full whitespace-normal! py-1! text-left ${on ? 'bg-accent' : 'text-muted-foreground'}`}>
              <Icon className="size-3.5 flex-none" aria-hidden /><span className="min-w-0 break-words">{keyword}</span>
            </button>
          )
        })}
      </div>
      {picked.length > 0 && (
        <button type="button" className="mt-3 flex h-9 items-center rounded-[10px] bg-primary px-4 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40" disabled={busy || typing} onClick={onSearch}>
          {busy ? 'Starting…' : `Search for ${picked.length} more keyword${picked.length === 1 ? '' : 's'}`}
        </button>
      )}
      {picked.length > 0 && typing && <p className="mt-1.5 text-[12.5px] text-muted-foreground">Add the address you typed below first, or clear it.</p>}
    </section>
  )
}
