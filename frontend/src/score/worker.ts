/// <reference lib="webworker" />
// Scoring runs here, off the typing thread, with the same package the server runs.
import { aiScore, blocksFromDoc, readinessFromDoc, score, type AiInput, type AiScore, type Brief, type PageMeta, type PMNode, type Readiness, type Result } from '@openoptimize/scorer'

export type ToWorker = { type: 'brief'; brief: Brief } | { type: 'doc'; id: number; doc: PMNode; meta: PageMeta; ai: AiInput | null }
export type FromWorker = { id: number; result: Result; readiness: Readiness; ai: AiScore | null }

let brief: Brief | null = null

self.onmessage = (event: MessageEvent<ToWorker>) => {
  const message = event.data
  if (message.type === 'brief') {
    brief = message.brief
    return
  }
  if (!brief) return
  const blocks = blocksFromDoc(message.doc)
  // Side by side: the AI search score and its tips never feed the content score.
  const reply: FromWorker = { id: message.id, result: score(brief, blocks, message.meta), readiness: readinessFromDoc(brief, message.doc, message.meta), ai: message.ai && aiScore(message.ai, blocks) }
  self.postMessage(reply)
}
