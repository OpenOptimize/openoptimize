import { useEffect, useRef, useState } from 'react'
import type { Brief, PageMeta, PMNode, Readiness, Result } from '@openoptimize/scorer'
import type { JSONContent } from '@tiptap/react'
import type { FromWorker, ToWorker } from './worker'

type Draft = { doc: JSONContent; meta: PageMeta }

export type Scored = { result: Result; readiness: Readiness }

/** The brief as the scorer reads it: the AI answers it keeps are evidence for later, not something the scorer reads, and they run to tens of kilobytes. */
export function forScoring(brief: Brief): Brief {
  const copy: Brief & { ai?: unknown } = { ...brief }
  delete copy.ai
  return copy
}

/** The live score and AI search readiness of `doc` and its SEO title and description against `brief`. Only the newest draft is ever waiting to be scored. */
export function useScore(brief: Brief, doc: JSONContent, meta: PageMeta): Scored | null {
  const [result, setResult] = useState<Scored | null>(null)
  const worker = useRef<Worker | null>(null)
  const busy = useRef(false)
  const waiting = useRef<Draft | null>(null)
  const sent = useRef(0)

  useEffect(() => {
    const w = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
    const post = (message: ToWorker) => w.postMessage(message)
    worker.current = w
    busy.current = false
    post({ type: 'brief', brief: forScoring(brief) })
    w.onmessage = (event: MessageEvent<FromWorker>) => {
      setResult({ result: event.data.result, readiness: event.data.readiness })
      const next = waiting.current
      waiting.current = null
      if (next) post({ type: 'doc', id: ++sent.current, doc: next.doc as PMNode, meta: next.meta })
      else busy.current = false
    }
    return () => {
      w.terminate()
      worker.current = null
    }
  }, [brief])

  useEffect(() => {
    const w = worker.current
    if (!w) return
    if (busy.current) {
      waiting.current = { doc, meta }
      return
    }
    busy.current = true
    const message: ToWorker = { type: 'doc', id: ++sent.current, doc: doc as PMNode, meta }
    w.postMessage(message)
  }, [doc, meta, brief])

  return result
}

// Counts toward the new value so the score visibly moves when you type.
export function useTicker(value: number): number {
  const [shown, setShown] = useState(value)
  const from = useRef(value)
  useEffect(() => {
    const start = from.current
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || Math.abs(value - start) > 12) {
      from.current = value
      setShown(value)
      return
    }
    const t0 = performance.now()
    let raf = 0
    const step = (t: number) => {
      const k = Math.min(1, (t - t0) / 350)
      const v = Math.round(start + (value - start) * (1 - Math.pow(1 - k, 3)))
      setShown(v)
      from.current = v
      if (k < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [value])
  return shown
}
