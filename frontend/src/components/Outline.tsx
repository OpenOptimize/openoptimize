import { useMemo, useState } from 'react'
import type { Brief } from '@openoptimize/scorer'
import { useEditorState } from '@tiptap/react'
import { Check, Plus } from 'lucide-react'
import { covered } from '@/lib/cover'
import { outlineOf, type Heading } from '@/lib/outline'
import { CoverButton, useCover, type CoverInto } from './CoverButton'
import { SiteIcon } from './SiteIcon'

export type AddHeading = (level: 2 | 3, text: string) => void

/** The headings the ranking pages use and the questions searchers ask. For reading and borrowing: none of it is scored. */
export function OutlinePanel({ brief, add, instructions }: { brief: Brief; add?: AddHeading; instructions?: CoverInto }) {
  const outline = useMemo(() => outlineOf(brief), [brief])
  const [added, setAdded] = useState<Set<string>>(() => new Set())
  // Read from the editor, so a line the person deletes or retypes there can be added again.
  const lines = useEditorState({ editor: instructions?.editor ?? null, selector: ({ editor }) => (editor ? [...covered(editor.state.doc)].join('\n') : '') })
  const cover = useCover(instructions, lines ?? '')

  const row = (key: string, h: Heading) => (
    <li key={key} className="flex items-start gap-2 px-3 py-1.5" style={{ paddingLeft: h.level === 3 ? 28 : undefined }}>
      <span className={`min-w-0 flex-1 ${h.level === 3 ? 'text-muted-foreground' : ''}`}>
        {h.text}
        {cover.has(h.text) && <span className="block text-[12px] text-muted-foreground">In the instructions</span>}
      </span>
      {instructions && <CoverButton cover={cover} text={h.text} />}
      {add && (
        <button
          className="grid size-6 flex-none place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
          aria-label={added.has(key) ? `Added to the draft: ${h.text}` : `Add to the end of the draft: ${h.text}`}
          title={added.has(key) ? 'Added to the end of the draft' : 'Add to the end of the draft'}
          onClick={() => { add(h.level, h.text); setAdded((old) => new Set(old).add(key)) }}
        >
          {added.has(key) ? <Check className="size-3.5" /> : <Plus className="size-3.5" />}
        </button>
      )}
    </li>
  )
  const questions = (title: string, sub: string, list: string[], id: string) => list.length > 0 && (
    <section className="mt-5">
      <h3 className="font-medium">{title}</h3>
      <p className="ev-sub">{sub}</p>
      <ul className="box mt-2 divide-y">{list.map((q, i) => row(`${id}-${i}`, { level: 2, text: q }))}</ul>
    </section>
  )

  return (
    <div className="ev">
      <div className="ev-title">Outline</div>
      <div className="ev-sub">What the ranking pages cover and what searchers ask. A guide for planning your piece: it is not scored.{add ? ' The plus adds a line to the end of your draft as a subheading.' : ''}{instructions ? ' The list button puts a line under “Cover these” in the instructions.' : ''}</div>
      {cover.notes}
      {questions('Questions from the search', 'Shown in the search results for this brief’s keywords.', outline.searched, 'q')}
      {questions('Questions the pages answer', 'Subheadings on the ranking pages worded as a question.', outline.asked, 'a')}
      <section className="mt-5">
        <h3 className="font-medium">Headings on each page</h3>
        {!outline.kept ? (
          <p className="ev-sub">This brief was built before headings were kept. Rebuild it from Pages to see them.</p>
        ) : (
          <div className="mt-2 space-y-1.5">
            {outline.pages.map((p, i) => (
              <details key={p.url} className="box" open={i === 0}>
                <summary className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-accent">
                  <span className="w-4 flex-none text-right text-[12px] tabular-nums text-muted-foreground">{p.rank || '+'}</span>
                  <SiteIcon site={p.url} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{p.domain}</span>
                    <span className="block truncate text-[12.5px] text-muted-foreground" title={p.title}>{p.title}</span>
                  </span>
                  <span className="flex-none text-[12.5px] tabular-nums text-muted-foreground">{p.headings.length}</span>
                </summary>
                {p.headings.length > 0
                  ? <ul className="divide-y border-t">{p.headings.map((h, n) => row(`${p.url}-${n}`, h))}</ul>
                  : <p className="border-t px-3 py-2 text-muted-foreground">No subheadings found on this page.</p>}
              </details>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
