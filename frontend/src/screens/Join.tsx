import { useState, type FormEvent } from 'react'
import { useParams } from 'react-router'
import { Notice } from '@/components/Head'
import { api, ApiError } from '@/lib/api'
import { Centered } from '@/lib/session'
import { roleLabel } from '@/lib/roles'
import type { InvitePreview, Session } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Field, Frame, primary } from './Auth'

type ResetPreview = { email: string }

function useSend(path: string) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async (body: Record<string, string>, before?: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    try {
      await before?.()
      await api.post<Session>(path, body)
      // A full load, so the app starts with the new session and its fresh CSRF token.
      window.location.assign('/briefs')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t set up your account. Try again.')
      setBusy(false)
    }
  }
  return { error, busy, send }
}

function Unusable({ message }: { message: string }) {
  return <Frame title="This link does not work" sub={message}><div /></Frame>
}

/** Opened from an invite link: choose a name and password, and join the workspace. An email
 * that already has a login signs in to it instead; the invite never sets its password. */
export function AcceptInvite() {
  const { token = '' } = useParams()
  const { data, error } = useLoad(() => api.get<InvitePreview>(`/access/invite/${token}`), [token])
  const { error: sendError, busy, send } = useSend(`/access/invite/${token}`)
  if (error) return <Unusable message={error.message} />
  if (!data) return <Centered>Loading…</Centered>
  const as = `as ${/^[aeiou]/i.test(data.role) ? 'an' : 'a'} ${roleLabel(data.role).toLowerCase()}`
  if (data.has_login && data.signed_in) {
    return (
      <Frame title={`Join ${data.workspace}`} sub={`You were invited ${as}. You are signed in as ${data.email}.`}>
        {sendError && <div className="mt-4"><Notice tone="over">{sendError}</Notice></div>}
        <button className={primary} disabled={busy} onClick={() => void send({})}>{busy ? 'Joining…' : 'Accept the invite'}</button>
      </Frame>
    )
  }
  if (data.has_login) {
    const signIn = (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault()
      const password = String(new FormData(e.currentTarget).get('password'))
      void send({}, () => api.post('/login', { email: data.email, password }))
    }
    return (
      <Frame title={`Join ${data.workspace}`} sub={`You were invited ${as}. ${data.email} already has a login: sign in to accept.`}>
        <form onSubmit={signIn}>
          <input type="hidden" name="username" autoComplete="username" value={data.email} />
          <Field label="Password" name="password" type="password" autoComplete="current-password" required autoFocus />
          {sendError && <div className="mt-4"><Notice tone="over">{sendError}</Notice></div>}
          <button className={primary} disabled={busy}>{busy ? 'Joining…' : 'Sign in and join'}</button>
        </form>
      </Frame>
    )
  }
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void send({ name: String(f.get('name')), password: String(f.get('password')) })
  }
  return (
    <Frame title={`Join ${data.workspace}`} sub={`You were invited ${as}, as ${data.email}. Choose a name and a password to finish.`}>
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

/** Opened from a reset link an owner or admin made, or one made on the server. */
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
