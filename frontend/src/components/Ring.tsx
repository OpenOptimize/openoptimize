export function Ring({ value, target, size = 16 }: { value: number | null; target: number; size?: number }) {
  const r = 6
  const c = 2 * Math.PI * r
  const done = value !== null && value >= target
  return (
    <svg viewBox="0 0 16 16" style={{ width: size, height: size }} className="flex-none" aria-hidden>
      <circle cx="8" cy="8" r={r} fill="none" stroke="var(--track)" strokeWidth="2.5" strokeDasharray={value === null ? '2 2' : undefined} />
      {value !== null && <circle cx="8" cy="8" r={r} fill="none" stroke={done ? 'var(--good)' : 'var(--warn)'} strokeWidth="2.5" strokeLinecap="round" strokeDasharray={`${(c * value) / 100} ${c}`} transform="rotate(-90 8 8)" />}
    </svg>
  )
}
