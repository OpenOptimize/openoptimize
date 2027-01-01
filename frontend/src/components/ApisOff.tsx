import { Check, CircleHelp, ExternalLink, X } from 'lucide-react'
import type { GoogleApi } from '@/lib/types'

const link = 'inline-flex items-center gap-1 font-medium underline underline-offset-2 hover:no-underline disabled:opacity-60'

/** The Google APIs an install needs, which are off, and where to turn each one on. */
export function ApisOff({ apis, fallback, loading, again }: { apis?: GoogleApi[]; fallback: string; loading: boolean; again: () => void }) {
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
              <span><b className="font-medium">{a.name}</b>: {a.on ? 'on' : a.on === null ? 'couldn’t be checked' : 'off'}. {a.about}.{' '}
              {!a.on && <a className={link} href={a.link} target="_blank" rel="noreferrer">{a.on === null ? 'Check it' : 'Turn on'}<span className="sr-only"> {a.name}</span><ExternalLink className="size-3.5" /></a>}</span>
            </li>
          )
        })}
      </ul>
      <p>Google can take a few minutes after you turn one on. <button type="button" className={link} disabled={loading} onClick={again}>{loading ? 'Checking…' : 'Check again'}</button></p>
    </div>
  )
}
