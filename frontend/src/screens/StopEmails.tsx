// Where an email's last link leads: one button that takes that address off (decision 0234).
// Nothing happens until it is pressed, as mail programs open links by themselves.
import { useState } from 'react'
import { Notice } from '@/components/Head'
import { primary } from '@/components/site/bits'
import { api, ApiError } from '@/lib/api'
import { useTitle } from '@/lib/page'

export function StopEmails() {
  useTitle('Stop emails')
  const [state, setState] = useState<'' | 'busy' | 'done'>('')
  const [error, setError] = useState('')
  const stop = async () => {
    setState('busy')
    setError('')
    try {
      // After the #, so it is never in a server's log.
      await api.post('/stop-emails', { token: window.location.hash.slice(1) })
      setState('done')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setState('')
    }
  }
  return (
    <div className="flex h-full flex-col p-2 text-[13.5px]">
      <main className="card flex min-h-0 flex-1 flex-col overflow-auto p-6">
        <div className="m-auto grid w-full max-w-[320px] gap-3">
          <h1 className="text-[16px] font-semibold">{state === 'done' ? 'You won’t get these emails any more' : 'Stop getting this report by email?'}</h1>
          {state !== 'done' && <p className="text-muted-foreground">Only your address is taken off.</p>}
          {error && <Notice tone="over">{error}</Notice>}
          {state !== 'done' && <button type="button" disabled={state === 'busy'} className={primary} onClick={() => void stop()}>Stop these emails</button>}
        </div>
      </main>
    </div>
  )
}
