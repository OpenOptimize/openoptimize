// Turn the editor's document into a Word file. The library is large, so it is
// loaded only when someone asks for a Word export.
import type { JSONContent } from '@tiptap/react'
import type { Paragraph, ParagraphChild, Table, IParagraphOptions, IRunOptions } from 'docx'
import { safeLink } from './export'
import { keptAddresses, type ImageAddresses } from './image-address'

type FileChild = Paragraph | Table

export type Picture = { data: ArrayBuffer; type: 'png' | 'jpg' | 'gif' | 'bmp'; width: number; height: number }
/** `addresses` says where an uploaded image is loaded from, and the full address that links to one that cannot go in the file. */
type Options = { title: string; description?: string; custom?: [string, string][]; picture?: (src: string) => Promise<Picture | null>; addresses?: ImageAddresses }

const TYPES: Record<string, Picture['type']> = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/gif': 'gif', 'image/bmp': 'bmp' }
const PAGE_WIDTH = 600 // pixels of text width on a default page
const ORDERED = 'ordered'

/** Fetch a picture for the Word file. Null when the browser may not read it or Word cannot hold it; the export then links to it. */
export async function loadPicture(src: string): Promise<Picture | null> {
  try {
    const res = await fetch(src)
    if (!res.ok) return null
    const blob = await res.blob()
    const type = TYPES[blob.type]
    if (!type) return null
    const size = await createImageBitmap(blob)
    return { data: await blob.arrayBuffer(), type, width: size.width, height: size.height }
  } catch {
    return null
  }
}

export async function toDocx(doc: JSONContent, { title, description, custom = [], picture, addresses = keptAddresses }: Options): Promise<Blob> {
  const d = await import('docx')
  let lists = 0

  const runs = (nodes: JSONContent[] | undefined, base: IRunOptions = {}): ParagraphChild[] =>
    (nodes ?? []).flatMap((node): ParagraphChild[] => {
      if (node.type === 'hardBreak') return [new d.TextRun({ ...base, break: 1 })]
      if (node.type !== 'text') return runs(node.content, base)
      const has = (mark: string) => (node.marks ?? []).some((m) => m.type === mark)
      const link = (node.marks ?? []).find((m) => m.type === 'link')?.attrs?.href
      const style: IRunOptions = {
        ...base,
        text: node.text ?? '',
        ...(has('bold') && { bold: true }),
        ...(has('italic') && { italics: true }),
        ...(has('strike') && { strike: true }),
        ...(has('underline') && { underline: {} }),
        ...(has('highlight') && { highlight: 'yellow' as const }),
        ...(has('code') && { font: 'Courier New' }),
      }
      if (typeof link !== 'string' || !safeLink(link)) return [new d.TextRun(style)]
      return [new d.ExternalHyperlink({ link, children: [new d.TextRun({ ...style, style: 'Hyperlink' })] })]
    })

  type Frame = { para?: Partial<IParagraphOptions>; run?: IRunOptions; depth: number }

  async function image(node: JSONContent, frame: Frame): Promise<FileChild[]> {
    const src = String(node.attrs?.src ?? '')
    const alt = String(node.attrs?.alt ?? '')
    const caption = typeof node.attrs?.caption === 'string' ? node.attrs.caption.trim() : ''
    const align = node.attrs?.align === 'center' ? d.AlignmentType.CENTER : node.attrs?.align === 'right' ? d.AlignmentType.RIGHT : undefined
    const para = { ...frame.para, ...(align && { alignment: align }) }
    const under = caption ? [new d.Paragraph({ ...para, children: [new d.TextRun({ ...frame.run, text: caption, italics: true })] })] : []
    const found = picture ? await picture(addresses.shown(src)) : null
    if (!found) {
      // Word needs the picture itself; when it cannot be read, the reader still gets where it is.
      const label = new d.TextRun({ text: alt ? `Image: ${alt}` : 'Image', style: 'Hyperlink' })
      return [new d.Paragraph({ ...para, children: [safeLink(src) ? new d.ExternalHyperlink({ link: addresses.outside(src), children: [label] }) : label] }), ...under]
    }
    // As wide as it is in the draft: a share of the page, and never larger than the picture itself.
    const share = typeof node.attrs?.width === 'number' ? node.attrs.width / 100 : 1
    const scale = Math.min(1, (PAGE_WIDTH * share) / found.width)
    const transformation = { width: Math.round(found.width * scale), height: Math.round(found.height * scale) }
    const altText = { name: alt || 'Image', description: alt, title: alt }
    return [new d.Paragraph({ ...para, children: [new d.ImageRun({ type: found.type, data: found.data, transformation, altText })] }), ...under]
  }

  async function list(node: JSONContent, frame: Frame): Promise<FileChild[]> {
    const ordered = node.type === 'orderedList'
    // Each numbered list at the top level counts from one; lists inside it share its numbering.
    const instance = ordered && frame.depth === 0 ? ++lists : lists
    const out: FileChild[] = []
    for (const item of node.content ?? []) {
      let first = true
      for (const child of item.content ?? []) {
        if (child.type === 'bulletList' || child.type === 'orderedList') {
          out.push(...(await list(child, { ...frame, depth: frame.depth + 1 })))
          continue
        }
        const marker = ordered ? { numbering: { reference: ORDERED, level: frame.depth, instance } } : { bullet: { level: frame.depth } }
        const para = first ? marker : { indent: { left: 720 * (frame.depth + 1) } }
        out.push(...(await blocks(child, { ...frame, para: { ...frame.para, ...para } })))
        first = false
      }
    }
    return out
  }

  async function table(node: JSONContent): Promise<FileChild> {
    const rows = []
    for (const row of node.content ?? []) {
      const cells = []
      for (const cell of row.content ?? []) {
        const head = cell.type === 'tableHeader'
        const children: FileChild[] = []
        for (const child of cell.content ?? []) children.push(...(await blocks(child, { depth: 0, run: head ? { bold: true } : {} })))
        cells.push(
          new d.TableCell({
            children: children.length ? children : [new d.Paragraph({})],
            columnSpan: Number(cell.attrs?.colspan ?? 1),
            rowSpan: Number(cell.attrs?.rowspan ?? 1),
          }),
        )
      }
      rows.push(new d.TableRow({ children: cells, tableHeader: (row.content ?? []).every((c) => c.type === 'tableHeader') }))
    }
    return new d.Table({ rows, width: { size: 100, type: d.WidthType.PERCENTAGE } })
  }

  async function blocks(node: JSONContent, frame: Frame): Promise<FileChild[]> {
    switch (node.type) {
      case 'heading': {
        const all = [d.HeadingLevel.HEADING_1, d.HeadingLevel.HEADING_2, d.HeadingLevel.HEADING_3, d.HeadingLevel.HEADING_4, d.HeadingLevel.HEADING_5, d.HeadingLevel.HEADING_6]
        const level = all[Number(node.attrs?.level ?? 2) - 1] ?? d.HeadingLevel.HEADING_6
        return [new d.Paragraph({ heading: level, children: runs(node.content) })]
      }
      case 'paragraph':
        return [new d.Paragraph({ ...frame.para, children: runs(node.content, frame.run) })]
      case 'bulletList':
      case 'orderedList':
        return list(node, frame)
      case 'blockquote': {
        const quote = { indent: { left: 720 }, border: { left: { style: d.BorderStyle.SINGLE, size: 12, space: 12, color: '999999' } } }
        const out: FileChild[] = []
        for (const child of node.content ?? []) out.push(...(await blocks(child, { ...frame, para: { ...frame.para, ...quote } })))
        return out
      }
      case 'codeBlock': {
        const lines = (node.content ?? []).map((n) => n.text ?? '').join('').split('\n')
        return [new d.Paragraph({ children: lines.map((text, i) => new d.TextRun({ text, font: 'Courier New', ...(i > 0 && { break: 1 }) })) })]
      }
      case 'horizontalRule':
        return [new d.Paragraph({ thematicBreak: true })]
      case 'image':
        return await image(node, frame)
      case 'table':
        return [await table(node)]
      default: {
        const out: FileChild[] = []
        for (const child of node.content ?? []) out.push(...(await blocks(child, frame)))
        return out
      }
    }
  }

  const children: FileChild[] = []
  for (const node of doc.content ?? []) children.push(...(await blocks(node, { depth: 0 })))

  const formats = [d.LevelFormat.DECIMAL, d.LevelFormat.LOWER_LETTER, d.LevelFormat.LOWER_ROMAN]
  const levels = Array.from({ length: 9 }, (_, level) => ({
    level,
    format: formats[level % 3]!,
    text: `%${level + 1}.`,
    alignment: d.AlignmentType.START,
    style: { paragraph: { indent: { left: 720 * (level + 1), hanging: 360 } } },
  }))
  const file = new d.Document({ title, ...(description ? { description } : {}), ...(custom.length ? { customProperties: custom.map(([name, value]) => ({ name, value })) } : {}), numbering: { config: [{ reference: ORDERED, levels }] }, sections: [{ children }] })
  return d.Packer.toBlob(file)
}
