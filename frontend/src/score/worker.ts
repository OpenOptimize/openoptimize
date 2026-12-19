/// <reference lib="webworker" />
// Scoring runs here, off the typing thread, with the same package the server runs.
import { blocksFromDoc, readinessFromDoc, score, type Brief, type PageMeta, type PMNode, type Readiness, type Result } from '@openoptimize/scorer'

export type ToWorker = { type: 'brief'; brief: Brief } | { type: 'doc'; id: number; doc: PMNode; meta: PageMeta }
export type FromWorker = { id: number; result: Result; readiness: Readiness }

let brief: Brief | null = null

self.onmessage = (event: MessageEvent<ToWorker>) => {
  const message = event.data
  if (message.type === 'brief') {
    brief = message.brief
    return
  }
  if (!brief) return
  // Two results side by side: the AI search advice never feeds the content score.
  const reply: FromWorker = { id: message.id, result: score(brief, blocksFromDoc(message.doc), message.meta), readiness: readinessFromDoc(brief, message.doc, message.meta) }
  self.postMessage(reply)
}
