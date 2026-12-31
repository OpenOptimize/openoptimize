#!/usr/bin/env node
// Server entry point: JSON on stdin, JSON on stdout. The backend and the brief
// builder call this so that nothing outside this package ever counts or scores.
//
//   { "op": "score", "brief": Brief, "doc": TiptapDoc, "meta"?: PageMeta }  -> Result
//   { "op": "score", "brief": Brief, "blocks": Block[], "meta"?: PageMeta } -> Result
//   { "op": "readiness", "brief": Brief, "doc": TiptapDoc, "meta"?: PageMeta } -> Readiness
//   { "op": "readiness", "brief": Brief, "blocks": Block[], "meta"?: PageMeta, "tables"?: number, "lists"?: number } -> Readiness
//   { "op": "count", "terms": [{variants}], "docs": Block[][] } -> { counts: number[][], words: number[] }
//   { "op": "shape", "docs": Block[][] }                     -> Shape[]
//   { "op": "reading", "docs": Block[][] }                   -> Reading[]
//   { "op": "chars", "texts": string[] }                     -> number[]
//   { "op": "keys", "texts": string[] }                      -> string[] (texts with equal keys match the same uses)
//   { "op": "ai_score", "ai": AiInput, "doc": TiptapDoc }    -> AiScore (or "blocks" in place of "doc")
//   { "op": "ai_average", "pages": AiPageParts[], "weights"?: AiWeights } -> AiAverage | null
//   { "op": "ai_requests", "facts": string[], "doc": TiptapDoc, "alone"?: boolean } -> AiRequest[] (or "blocks")
//   { "op": "ai_read", "replies": { reply: string, request: AiRequest }[] } -> (AiTick | null)[][]
//   { "op": "link_targets", "brief": Brief, "pages": SitePage[], "own"?: string[] } -> LinkTargets
//   { "op": "suggest_links", "targets": LinkTarget[], "doc": TiptapDoc, "options"?: SuggestOptions } -> LinkSuggestions
//   { "op": "suggest_links", "targets": LinkTarget[], "blocks": Block[], "links"?: DraftLink[], "closed"?: Place[], "options"?: SuggestOptions } -> LinkSuggestions
//   { "op": "links_in", "targets": LinkTarget[], "doc": TiptapDoc, "options"?: SuggestOptions } -> DraftLinks
//   { "op": "add_link", "targets": LinkTarget[], "doc": TiptapDoc, "address": string, "place"?: string, "options"?: SuggestOptions } -> LinkAdded | LinkRefused
//   { "op": "inbound_target", "page": SitePage, "site": SitePage[] } -> LinkTarget | null
//   { "op": "inbound_links", "target": LinkTarget, "pages": FromPage[] } -> InboundMatch[]
//   { "op": "address_keys", "addresses": string[] }           -> (string | null)[] (addresses with equal keys are one page to a link)
//   { "op": "version" }                                      -> { scorer, schema }
import { addressKey } from './links/address.ts'
import { readReply, requestsFor, type AiRequest } from './ai/check.ts'
import { aiAverage, aiScore, type AiInput, type AiPageParts, type AiWeights } from './ai/score.ts'
import { addLink, linksIn } from './links/draft.ts'
import { inboundLinks, inboundTarget, type FromPage } from './links/inbound.ts'
import { suggestLinks, suggestLinksFromDoc, type DraftLink, type Place, type SuggestOptions } from './links/suggest.ts'
import { linkTargets, type LinkTarget, type SitePage } from './links/targets.ts'
import { compile, countTokens, tokenizeBlocks } from './match.ts'
import { SCORER_VERSION, chars, score, shape } from './score.ts'
import { readiness, readinessFromDoc } from './readiness.ts'
import { reading } from './reading.ts'
import { blocksFromDoc } from './tiptap.ts'
import { BREAK, tokenize } from './tokenize.ts'
import { SCHEMA_VERSION, type Block, type Brief, type PageMeta } from './types.ts'

type Request =
  | { op: 'version' }
  | { op: 'score'; brief: Brief; doc?: unknown; blocks?: Block[]; meta?: Partial<PageMeta> }
  | { op: 'readiness'; brief: Brief; doc?: unknown; blocks?: Block[]; meta?: Partial<PageMeta>; tables?: number; lists?: number }
  | { op: 'ai_score'; ai: AiInput; doc?: unknown; blocks?: Block[] }
  | { op: 'ai_average'; pages: AiPageParts[]; weights?: AiWeights | null }
  | { op: 'ai_requests'; facts: string[]; doc?: unknown; blocks?: Block[]; alone?: boolean }
  | { op: 'ai_read'; replies: { reply: string; request: Pick<AiRequest, 'facts' | 'shown'> }[] }
  | { op: 'link_targets'; brief: Brief; pages: SitePage[]; own?: string[] | null }
  | { op: 'suggest_links'; targets: LinkTarget[]; doc?: unknown; blocks?: Block[]; links?: DraftLink[] | null; closed?: Place[] | null; options?: SuggestOptions | null }
  | { op: 'links_in'; targets: LinkTarget[]; doc: unknown; options?: SuggestOptions | null }
  | { op: 'add_link'; targets: LinkTarget[]; doc: unknown; address: string; place?: string | null; options?: SuggestOptions | null }
  | { op: 'inbound_target'; page: SitePage; site: SitePage[] }
  | { op: 'inbound_links'; target: LinkTarget; pages: FromPage[] }
  | { op: 'address_keys'; addresses: string[] }
  | { op: 'count'; terms: { variants: string[] }[]; docs: Block[][] }
  | { op: 'shape'; docs: Block[][] }
  | { op: 'reading'; docs: Block[][] }
  | { op: 'chars'; texts: string[] }
  | { op: 'keys'; texts: string[] }

function handle(req: Request): unknown {
  switch (req.op) {
    case 'version':
      return { scorer: SCORER_VERSION, schema: SCHEMA_VERSION }
    case 'score':
      return score(req.brief, req.blocks ?? blocksFromDoc((req.doc ?? {}) as never), {
        title: req.meta?.title ?? '',
        description: req.meta?.description ?? '',
      })
    case 'readiness': {
      const meta = { title: req.meta?.title ?? '', description: req.meta?.description ?? '' }
      if (req.blocks) return readiness(req.brief, req.blocks, meta, req.tables ?? 0, req.lists ?? 0)
      return readinessFromDoc(req.brief, (req.doc ?? {}) as never, meta)
    }
    case 'ai_score':
      return aiScore(req.ai, req.blocks ?? blocksFromDoc((req.doc ?? {}) as never))
    case 'ai_average':
      return aiAverage(req.pages, req.weights ?? undefined)
    case 'ai_requests': {
      const blocks = req.blocks ?? blocksFromDoc((req.doc ?? {}) as never)
      return requestsFor(req.facts, blocks.map((b) => b.text).join('\n'), req.alone)
    }
    case 'ai_read':
      return req.replies.map((r) => readReply(r.reply, r.request))
    case 'inbound_target':
      return inboundTarget(req.page, req.site)
    case 'inbound_links':
      return inboundLinks(req.target, req.pages)
    case 'address_keys':
      return req.addresses.map(addressKey)
    case 'link_targets':
      return linkTargets(req.brief, req.pages, req.own ?? [])
    case 'suggest_links':
      if (req.blocks) return suggestLinks(req.targets, req.blocks, req.links ?? [], req.options ?? {}, req.closed ?? [])
      return suggestLinksFromDoc(req.targets, (req.doc ?? {}) as never, req.options ?? {})
    case 'links_in':
      return linksIn(req.targets, (req.doc ?? {}) as never, req.options ?? {})
    case 'add_link':
      return addLink(req.targets, (req.doc ?? {}) as never, req.address, req.place, req.options ?? {})
    case 'count': {
      const m = compile(req.terms)
      const counts: number[][] = []
      const words: number[] = []
      for (const blocks of req.docs) {
        const tokens = tokenizeBlocks(blocks)
        counts.push(countTokens(m, tokens))
        words.push(tokens.reduce((s, t) => s + (t === BREAK ? 0 : 1), 0))
      }
      return { counts, words }
    }
    case 'shape':
      return req.docs.map(shape)
    case 'reading':
      return req.docs.map(reading)
    case 'chars':
      return req.texts.map(chars)
    case 'keys':
      return req.texts.map((t) => tokenize(t).filter((x) => x !== BREAK).join(' '))
    default:
      throw new Error(`Unknown op: ${(req as { op: string }).op}`)
  }
}

const chunks: Buffer[] = []
process.stdin.on('data', (c: Buffer) => chunks.push(c))
process.stdin.on('end', () => {
  try {
    process.stdout.write(JSON.stringify(handle(JSON.parse(Buffer.concat(chunks).toString('utf8')) as Request)))
  } catch (e) {
    process.stderr.write(String(e instanceof Error ? e.message : e))
    process.exitCode = 1
  }
})
