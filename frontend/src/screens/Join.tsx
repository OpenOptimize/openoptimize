import { useState, type FormEvent } from 'react'
import { useParams } from 'react-router'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import { Centered } from '@/lib/session'
import type { Session } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Field, Frame, primary } from './Auth'

type InvitePreview = { email: string; workspace: string }
type ResetPreview = { email: string }

function useSend(path: string) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async (body: Record<string, string>) => {
    setBusy(true)
    setError('')
    try {
      await api.post<Session>(path, body)
      // A full load, so the app starts with the new session and its fresh CSRF token.
      window.location.assign('/briefs')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return { error, busy, send }
}

function Unusable({ message }: { message: string }) {
  return <Frame title="This link does not work" sub={message}><div /></Frame>
}

/** Opened from an invite link: choose a name and password, and join the workspace. */
export function AcceptInvite() {
  const { token = '' } = useParams()
  const { data, error } = useLoad(() => api.get<InvitePreview>(`/access/invite/${token}`), [token])
  const { error: sendError, busy, send } = useSend(`/access/invite/${token}`)
  if (error) return <Unusable message={error.message} />
  if (!data) return <Centered>Loading…</Centered>
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void send({ name: String(f.get('name')), password: String(f.get('password')) })
  }
  return (
    <Frame title={`Join ${data.workspace}`} sub={`You were invited as ${data.email}. Choose a name and a password to finish.`}>
      <form onSubmit={onSubmit}>
        <input type="hidden" name="username" autoComplete="username" value={data.email} />
        <Field label="Your name" name="name" autoComplete="name" required autoFocus maxLength={120} />
        <Field label="Password" name="password" type="password" autoComplete="new-password" required minLength={10} hint="At least 10 characters, and not a common password." />
        {sendError && <div className="mt-4"><Notice tone="over">{sendError}</Notice></div>}
        <button className={primary} disabled={busy}>{busy ? 'Joining…' : 'Join workspace'}</button>
      </form>
    </Frame>
  )
}

/** Opened from a reset link an owner made, or one made on the server. */
export function ResetPassword() {
  const { token = '' } = useParams()
  const { data, error } = useLoad(() => api.get<ResetPreview>(`/access/reset/${token}`), [token])
  const { error: sendError, busy, send } = useSend(`/access/reset/${token}`)
  if (error) return <Unusable message={error.message} />
  if (!data) return <Centered>Loading…</Centered>
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    void send({ password: String(new FormData(e.currentTarget).get('password')) })
  }
  return (
    <Frame title="Choose a new password" sub={`For ${data.email}. You will be signed out everywhere else.`}>
      <form onSubmit={onSubmit}>
        <input type="hidden" name="username" autoComplete="username" value={data.email} />
        <Field label="New password" name="password" type="password" autoComplete="new-password" required autoFocus minLength={10} hint="At least 10 characters, and not a common password." />
        {sendError && <div className="mt-4"><Notice tone="over">{sendError}</Notice></div>}
        <button className={primary} disabled={busy}>{busy ? 'Saving…' : 'Set password and sign in'}</button>
      </form>
    </Frame>
  )
}
