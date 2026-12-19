// AI search advice and its working. The checks and their wording come from the scorer; this only shows them.
import type { Readiness } from '@openoptimize/scorer'

/** How many checks still have something to do, as a short phrase. Advice only, so no number out of 100. */
export const adviceSummary = (readiness: Readiness) => {
  const open = readiness.checks.filter((c) => !c.pass).length
  return open === 0 ? 'Nothing to change' : `${open} ${open === 1 ? 'suggestion' : 'suggestions'}`
}

export function ReadinessEvidence({ readiness }: { readiness: Readiness }) {
  return (
    <div className="ev">
      <div className="ev-title">AI search advice</div>
      <div className="ev-sub">{adviceSummary(readiness)}. Advice only: it gives no number and never changes the content score.</div>
      <div className="ev-parts">
        {readiness.checks.map((c) => (
          <div key={c.id} data-pass={c.pass}>
            <div className="ev-part-top">
              <span className="flex items-center gap-2"><span className="ev-dot" data-pass={c.pass} />{c.name}</span>
              <span className="ev-calc">{c.pass ? 'Done' : 'To do'}</span>
            </div>
            <div className="text-[13px]">{c.found}</div>
            {!c.pass && <div className="mt-1 text-[13px] font-medium">{c.fix}</div>}
            <div className="ev-part-note">{c.about}</div>
          </div>
        ))}
      </div>
      <p className="ev-note">
        Plain rules about how easy the draft is to quote in an AI answer: no language model, no randomness, the same result in the browser and on the server. Scorer {readiness.scorer}.
      </p>
    </div>
  )
}
