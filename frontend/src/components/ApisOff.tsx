import { useEffect, useRef, useState, type RefObject } from 'react'
import { Check, CircleHelp, ExternalLink, X } from 'lucide-react'
import type { GoogleApi } from '@/lib/types'

const link = 'font-medium underline underline-offset-2 hover:no-underline aria-disabled:opacity-60'

/** Asks again, and says so while it waits. `home` takes the focus if the answer removes this button. */
export function CheckAgain({ label, again, home }: { label: string; again: () => Promise<boolean>; home: RefObject<HTMLElement | null> }) {
  const [checking, setChecking] = useState(false)
  const pressed = useRef(false)
  useEffect(() => () => {
    if (pressed.current) home.current?.focus()
  }, [home])
  // Only once the button is known to have stayed: the answer can remove it in this same step.
  useEffect(() => { if (!checking) pressed.current = false }, [checking])
  const check = async () => {
    if (checking) return
    pressed.current = true
    setChecking(true)
    await again()
    setChecking(false)
  }
  // Not `disabled`, which would drop the focus while it waits.
  return <button type="button" className={link} aria-disabled={checking} onClick={() => void check()}><span aria-live="polite">{checking ? 'Checking…' : label}</span></button>
}

/** The Google APIs an install needs, which are off, and where to turn each one on. */
export function ApisOff({ apis, fallback, again, home }: { apis?: GoogleApi[]; fallback: string; again: () => Promise<boolean>; home: RefObject<HTMLElement | null> }) {
  if (!apis?.length) return <>{fallback}</>
  return (
    <div className="grid gap-2">
      <p>Google Analytics needs these turned on in this install’s Google project. They’re free.</p>
      <ul className="grid gap-1.5" aria-label="Google APIs needed">
        {apis.map((a) => {
          const Icon = a.on ? Check : a.on === null ? CircleHelp : X
          return (
            <li key={a.name} className="flex items-start gap-2">
              <Icon className="mt-0.5 size-4 flex-none" aria-hidden />
              <span>
                <b className="font-medium">{a.name}</b>: {a.on ? 'on' : a.on === null ? 'couldn’t be checked' : 'off'}. {a.about}.{' '}
                {!a.on && <a className={`inline-flex items-center gap-1 ${link}`} href={a.link} target="_blank" rel="noreferrer">{a.on === null ? 'Check it' : 'Turn on'}<span className="sr-only"> {a.name}</span><ExternalLink className="size-3.5" /></a>}
              </span>
            </li>
          )
        })}
      </ul>
      <p>Google can take a few minutes after you turn one on. <CheckAgain label="Check again" again={again} home={home} /></p>
    </div>
  )
}
