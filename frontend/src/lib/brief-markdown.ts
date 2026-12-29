// The brief as a Markdown document, to paste into a ticket or an email. It carries what a writer
// is asked to do and nothing about the draft: no score, no draft text, no ranking pages' text.
import { originalText, type Original } from './targets'
import type { Brief, Check } from '@openoptimize/scorer'
import type { JSONContent } from '@tiptap/react'
import { rangeText, tierLabel, tiers } from '@/components/Evidence'
import { escapeLineStart, escapeText, fileName, toMarkdown } from './export'
import { factsOf } from './facts'
import { keptAddresses, type ImageAddresses } from './image-address'
import { countryName, targetKeywords } from './keywords'
import { isBlank } from './writer-brief'

/**
 * Text that came from other sites or from AI answers, made safe to sit on one line of Markdown:
 * it can't start a block, format anything, link anywhere or open an HTML tag.
 */
export function plain(text: string): string {
  const line = text.replace(/[\s\u0000-\u001f\u007f-\u009f]+/g, ' ').trim()
  const escaped = escapeText(line).replace(/[<~]|=(?==)|&(?=#?\w+;)/g, '\\$&')
  return escapeLineStart(escaped).replace(/^([-+]|#{1,6})$/, '\\$1')
}

// Stands in for "<" while the instructions are turned into Markdown, so the escape is added once.
const ANGLE = '\uE000'

/**
 * The instructions as they sit under the document's own heading: their headings start a level
 * below it, and a "<" in their words stays a "<" rather than HTML. Words added from the outline
 * came from other sites.
 */
function nested(node: JSONContent): JSONContent {
  if (node.type === 'codeBlock' || node.marks?.some((m) => m.type === 'code')) return node
  const safe = (text: unknown) => (typeof text === 'string' ? text.replace(/</g, ANGLE) : text)
  return {
    ...node,
    ...(node.text === undefined ? {} : { text: safe(node.text) as string }),
    ...(node.type === 'heading' ? { attrs: { ...node.attrs, level: Math.min(6, Math.max(3, Number(node.attrs?.level ?? 2) + 1)) } } : {}),
    ...(node.type === 'image' ? { attrs: { ...node.attrs, alt: safe(node.attrs?.alt), caption: safe(node.attrs?.caption) } } : {}),
    ...(node.content ? { content: node.content.map(nested) } : {}),
  }
}

const number = (n: number) => n.toLocaleString('en-AU')
const span = (min: number, max: number) => (min === max ? number(min) : `${number(min)} to ${number(max)}`)
const uses = (t: { min: number; max: number }) => `${rangeText(t)} ${t.min === 1 && t.max === 1 ? 'use' : 'uses'}`

/** Marks a target someone set, with what the ranking pages gave. Undefined when nobody changed it. */
const mark = (original?: Original | null) => (original === undefined ? '' : `. Set for this brief. ${originalText(original)}`)

/** One line for each length, structure or keyword placement target the brief has. A mark on a target a person set belongs here. */
function targets(brief: Brief): string[] {
  const line = (label: string, value: string) => `- ${label}: ${value}`
  const { goal, min = 0, max = 0 } = brief.words ?? {}
  const words = goal
    ? [line('Words', `${number(goal)} or more (a guide, not scored)${mark({ min, max })}`)]
    : max > 0 ? [line('Words', `${span(min, max)} (a guide, not scored)`)] : []
  const checks = (brief.checks ?? []).flatMap((c: Check): string[] => {
    switch (c.kind) {
      case 'keyword_in_title':
        return [line('Main keyword', 'in the title')]
      case 'keyword_in_intro':
        return [line('Main keyword', 'in the first 100 words')]
      case 'keyword_in_seo_title':
        return [line('Main keyword', 'in the SEO title')]
      case 'keyword_in_description':
        return [line('Main keyword', 'in the meta description')]
      case 'min_subheadings':
        return [line('Subheadings', `at least ${number(c.min)}`)]
      case 'subheading_range':
        return [line('Subheadings', span(c.min, c.max) + mark(c.original))]
      case 'paragraph_range':
        return [line('Paragraphs', span(c.min, c.max) + mark(c.original))]
      case 'image_range':
        return [line('Images', span(c.min, c.max) + mark(c.original))]
      case 'terms_in_subheadings':
        return [line('Terms used in subheadings', `at least ${number(c.min)}`)]
      case 'seo_title_length':
        return [line('SEO title', `${span(c.min, c.max)} characters`)]
      case 'description_length':
        return [line('Meta description', `${span(c.min, c.max)} characters`)]
      default:
        return []
    }
  })
  return [...words, ...checks]
}

const languages = new Intl.DisplayNames(['en-AU'], { type: 'language' })
function languageName(code: string): string {
  try {
    return languages.of(code) ?? code
  } catch {
    return code
  }
}

export type BriefDocument = {
  brief: Brief
  /** The instructions as they are on screen. */
  instructions?: JSONContent
  /** The facts the person set aside, by their text. They are not asked of a writer. */
  ignored?: string[]
  /** Gives each uploaded image in the instructions its address outside the app. */
  outside?: ImageAddresses['outside']
}

export function briefMarkdown({ brief, instructions, ignored = [], outside = keptAddresses.outside }: BriefDocument): string {
  const section = (title: string, body: string) => (body ? `## ${title}\n\n${body}` : '')
  const bullets = (items: string[]) => items.join('\n')

  const { country = '', language = '', device = '' } = brief.locale ?? {}
  const market = bullets([
    ...(country ? [`- Country: ${plain(countryName(country))}`] : []),
    ...(language ? [`- Language: ${plain(languageName(language))}`] : []),
    ...(device ? [`- Device: ${plain(device)}`] : []),
  ])

  const written = instructions && !isBlank(instructions)
    ? toMarkdown(nested(instructions), outside).trim().replaceAll(ANGLE, '\\<')
    : ''

  // A keyword whose term the person left out is left out here too.
  const keywords = targetKeywords(brief).filter((k) => !k.off)
  const keywordLines = keywords.map((k) => `- ${plain(k.keyword)}${k.main ? ' (main)' : ''}${k.term ? `: ${uses(k.term)}` : ''}`)

  // Terms the person left out are kept apart in `off`, so none of them is here.
  // Only the term on a keyword's own line is skipped: an older brief can hold a second spelling with
  // its own range, which is still counted.
  const listed = new Set(keywords.map((k) => k.term?.id))
  const groups = tiers.flatMap((tier) => {
    const terms = brief.terms.filter((t) => t.tier === tier && !listed.has(t.id))
    return terms.length ? [`### ${tierLabel[tier]}\n\n${bullets(terms.map((t) => `- ${plain(t.term)}: ${uses(t)}`))}`] : []
  })

  const questions = (brief.questions ?? []).map(plain).filter(Boolean).map((q) => `- ${q}`)

  const { facts, asked } = factsOf(brief)
  const said = facts.filter((f) => !ignored.includes(f.text)).map((f) => {
    const count = f.answers === 0 ? '' : f.answers <= asked ? ` (said by ${f.answers} of ${asked} answers)` : ` (said by ${f.answers} ${f.answers === 1 ? 'answer' : 'answers'})`
    return `- ${plain(f.text)}${count}`
  })

  return `${[
    // A "#" at the end of a heading would be taken as the heading's close.
    `# Brief: ${plain(brief.keyword).replace(/ #(#*)$/, ' \\#$1')}`,
    market,
    section('Instructions', written),
    section('Target keywords', bullets(keywordLines)),
    section('Terms', groups.join('\n\n')),
    section('Length and structure', bullets(targets(brief))),
    section('Questions', bullets(questions)),
    section('What AI answers say', said.length ? `Not checked. Confirm each one before using it.\n\n${bullets(said)}` : ''),
  ].filter(Boolean).join('\n\n')}\n`
}

/** The file's name, apart from the draft's own export of the same keyword. */
export const briefFileName = (keyword: string) => {
  const name = fileName(keyword, 'md')
  return name === 'draft.md' ? 'brief.md' : name.replace(/\.md$/, '-brief.md')
}
