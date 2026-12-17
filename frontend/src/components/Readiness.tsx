// The AI search readiness dial and its working. The checks and their wording come from the scorer; this only shows them.
import type { Readiness } from '@openoptimize/scorer'

/** The dial's colour: green when most checks pass, yellow part way, orange when few do. Display only. */
export const readinessTone = (score: number) => (score >= 80 ? 'var(--good)' : score >= 50 ? 'var(--warn)' : 'var(--over)')

export function ReadinessDial({ value, size = 22 }: { value: number | null; size?: number }) {
  const r = 6
  const c = 2 * Math.PI * r
  return (
    <svg viewBox="0 0 16 16" style={{ width: size, height: size }} className="flex-none" aria-hidden>
      <circle cx="8" cy="8" r={r} fill="none" stroke="var(--track)" strokeWidth="2.5" strokeDasharray={value === null ? '2 2' : undefined} />
      {value !== null && value > 0 && <circle cx="8" cy="8" r={r} fill="none" stroke={readinessTone(value)} strokeWidth="2.5" strokeLinecap="round" strokeDasharray={`${(c * value) / 100} ${c}`} transform="rotate(-90 8 8)" />}
    </svg>
  )
}

export function ReadinessEvidence({ readiness }: { readiness: Readiness }) {
  const passed = readiness.checks.filter((c) => c.pass).length
  return (
    <div className="ev">
      <div className="flex items-center gap-2.5">
        <ReadinessDial value={readiness.score} size={26} />
        <div className="ev-title">AI search readiness {readiness.score} of 100</div>
      </div>
      <div className="ev-sub">{passed} of {readiness.checks.length} checks passed. A separate dial: it never changes the content score.</div>
      <div className="ev-parts">
        {readiness.checks.map((c) => (
          <div key={c.id} data-pass={c.pass}>
            <div className="ev-part-top">
              <span className="flex items-center gap-2"><span className="ev-dot" data-pass={c.pass} />{c.name}</span>
              <span className="ev-calc">{c.pass ? c.weight : 0} of {c.weight}</span>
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
