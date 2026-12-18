/// <reference lib="webworker" />
// Scoring runs here, off the typing thread, with the same package the server runs.
import { blocksFromDoc, readiness, score, tablesInDoc, listsInDoc, type Brief, type PageMeta, type PMNode, type Readiness, type Result } from '@openoptimize/scorer'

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
  const blocks = blocksFromDoc(message.doc)
  // Two results side by side: the readiness dial never feeds the content score.
  const reply: FromWorker = { id: message.id, result: score(brief, blocks, message.meta), readiness: readiness(brief, blocks, message.meta, tablesInDoc(message.doc), listsInDoc(message.doc)) }
  self.postMessage(reply)
}
