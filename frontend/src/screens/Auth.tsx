import { useState, type FormEvent, type ReactNode } from 'react'
import { Logo } from '@/components/Shell'
import { Notice } from '@/components/Head'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import type { Session } from '@/lib/types'
import { useTitle } from '@/lib/page'

export function Frame({ title, sub, children }: { title: string; sub: string; children: ReactNode }) {
  useTitle(title)
  return (
    <main className="grid h-full place-items-center overflow-y-auto p-6 text-[13.5px] max-sm:p-4">
      <div className="w-full max-w-[400px]">
        <div className="mb-6 flex justify-center"><Logo size={26} /></div>
        <div className="card p-7 max-sm:p-5">
          <h1 className="text-[20px] font-bold tracking-[-0.02em]">{title}</h1>
          <p className="mt-1 text-muted-foreground">{sub}</p>
          {children}
        </div>
      </div>
    </main>
  )
}

export function Field({ label, hint, ...props }: { label: string; hint?: string } & React.ComponentProps<'input'>) {
  return (
    <label className="mt-4 block">
      <span className="font-medium">{label}</span>
      <Input {...props} className="mt-1.5 h-9" />
      {hint && <span className="mt-1 block text-[12.5px] text-muted-foreground">{hint}</span>}
    </label>
  )
}

function useSubmit(path: string, done: (s: Session) => void) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (body: Record<string, string>) => {
    setBusy(true)
    setError('')
    try {
      done(await api.post<Session>(path, body))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
      setBusy(false)
    }
  }
  return { error, busy, submit }
}

export const primary = 'mt-6 flex h-9 w-full items-center justify-center rounded-[10px] bg-primary font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

export function Setup({ done }: { done: (s: Session) => void }) {
  const { error, busy, submit } = useSubmit('/setup', done)
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void submit({ name: String(f.get('name')), email: String(f.get('email')), password: String(f.get('password')), workspace: String(f.get('workspace') || 'My workspace') })
  }
  return (
    <Frame title="Set up OpenOptimize" sub="Create the first account. It owns this install.">
      <form onSubmit={onSubmit}>
        <Field label="Your name" name="name" autoComplete="name" required autoFocus />
        <Field label="Email" name="email" type="email" autoComplete="email" required />
        <Field label="Password" name="password" type="password" autoComplete="new-password" required minLength={10} hint="At least 10 characters." />
        <Field label="Workspace name" name="workspace" defaultValue="My workspace" required />
        {error && <div className="mt-4"><Notice tone="over">{error}</Notice></div>}
        <button className={primary} disabled={busy}>{busy ? 'Setting up…' : 'Create account'}</button>
      </form>
    </Frame>
  )
}

export function SignIn({ done }: { done: (s: Session) => void }) {
  const { error, busy, submit } = useSubmit('/login', done)
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    void submit({ email: String(f.get('email')), password: String(f.get('password')) })
  }
  return (
    <Frame title="Sign in" sub="Welcome back.">
      <form onSubmit={onSubmit}>
        <Field label="Email" name="email" type="email" autoComplete="email" required autoFocus />
        <Field label="Password" name="password" type="password" autoComplete="current-password" required />
        {error && <div className="mt-4"><Notice tone="over">{error}</Notice></div>}
        <button className={primary} disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </Frame>
  )
}
