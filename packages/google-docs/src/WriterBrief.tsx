import { useState, type ReactNode } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { draftHasContent, safeLink } from './convert'
import type { TiptapNode } from './types'

/** Rich text from OpenOptimize, read only. Anything it does not know is shown as its text. */
function renderNodes(nodes: TiptapNode[] | undefined): ReactNode[] {
  return (nodes ?? []).map((node, i) => renderNode(node, i))
}

function renderText(node: TiptapNode, key: number): ReactNode {
  let out: ReactNode = node.text ?? ''
  for (const mark of node.marks ?? []) {
    if (mark.type === 'bold') out = <strong>{out}</strong>
    else if (mark.type === 'italic') out = <em>{out}</em>
    else if (mark.type === 'strike') out = <s>{out}</s>
    else if (mark.type === 'link' && safeLink(mark.attrs.href)) {
      out = (
        <a href={mark.attrs.href} target="_blank" rel="noreferrer noopener" className="underline underline-offset-2">
          {out}
        </a>
      )
    }
  }
  return <span key={key}>{out}</span>
}

function renderNode(node: TiptapNode, key: number): ReactNode {
  const children = renderNodes(node.content)
  switch (node.type) {
    case 'text':
      return renderText(node, key)
    case 'hardBreak':
      return <br key={key} />
    case 'heading':
      return (
        <p key={key} className="font-semibold">
          {children}
        </p>
      )
    case 'bulletList':
      return (
        <ul key={key} className="list-disc pl-4">
          {children}
        </ul>
      )
    case 'orderedList':
      return (
        <ol key={key} className="list-decimal pl-4">
          {children}
        </ol>
      )
    case 'listItem':
      return <li key={key}>{children}</li>
    case 'blockquote':
      return (
        <blockquote key={key} className="border-l-2 pl-2 text-(--muted-foreground)">
          {children}
        </blockquote>
      )
    case 'horizontalRule':
      return <hr key={key} />
    case 'table':
      return (
        <table key={key} className="w-full border-collapse text-left">
          <tbody>{children}</tbody>
        </table>
      )
    case 'tableRow':
      return <tr key={key}>{children}</tr>
    case 'tableHeader':
    case 'tableCell':
      return (
        <td key={key} className="border px-1.5 py-1 align-top">
          {children}
        </td>
      )
    case 'image':
      return null
    default:
      return <div key={key}>{children}</div>
  }
}

/** The editor's instructions for the writer, kept beside the draft and never scored. */
export function WriterBrief({ doc }: { doc: TiptapNode | null | undefined }) {
  const [open, setOpen] = useState(true)
  if (!doc || !draftHasContent(doc)) return null
  return (
    <section aria-label="Writer’s brief" className="mx-2 mt-2 flex-none rounded-[10px] border">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex h-8 w-full items-center gap-1.5 px-2.5 text-left"
      >
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        <span className="text-[12px] font-medium">Writer’s brief</span>
        <span className="ml-auto text-[11px] text-(--muted-foreground)">Not scored</span>
      </button>
      {open && (
        <div className="max-h-40 space-y-1.5 overflow-y-auto px-2.5 pb-2.5 text-[12px] leading-snug">
          {renderNodes(doc.content)}
        </div>
      )}
    </section>
  )
}
