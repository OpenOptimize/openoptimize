import { useState, type FormEvent, type ReactNode } from 'react'
import { Head, Notice } from '@/components/Head'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { useSession } from '@/lib/session'
import type { User } from '@/lib/types'

const primary = 'flex h-8 items-center rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

function Section({ title, sub, children }: { title: string; sub: string; children: ReactNode }) {
  return (
    <section className="box p-5 max-sm:p-4">
      <h2 className="text-[15px] font-semibold">{title}</h2>
      <p className="mt-0.5 text-muted-foreground">{sub}</p>
      {children}
    </section>
  )
}

function Field({ label, hint, ...props }: { label: string; hint?: string } & React.ComponentProps<'input'>) {
  return (
    <label className="mt-4 block">
      <span className="font-medium">{label}</span>
      <Input {...props} className="mt-1.5 h-9" />
      {hint && <span className="mt-1 block text-[12.5px] text-muted-foreground">{hint}</span>}
    </label>
  )
}

type Said = { tone: 'low' | 'over'; text: string } | null

function useAction() {
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<Said>(null)
  const run = async (work: () => Promise<string>) => {
    setBusy(true)
    setSaid(null)
    try {
      setSaid({ tone: 'low', text: await work() })
    } catch (e) {
      setSaid({ tone: 'over', text: e instanceof ApiError ? e.message : 'Something went wrong. Try again.' })
    }
    setBusy(false)
  }
  return { busy, said, run }
}

function NameForm() {
  const { user, setUser } = useSession()
  const [name, setName] = useState(user.name)
  const { busy, said, run } = useAction()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    void run(async () => {
      setUser(await api.patch<User>('/account', { name }))
      return 'Name saved.'
    })
  }
  return (
    <Section title="Your name" sub="Shown to other people in the workspace.">
      <form onSubmit={submit}>
        <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} autoComplete="name" />
        <div className="mt-4 flex items-center gap-3">
          <button className={primary} disabled={busy || name.trim() === user.name}>Save name</button>
        </div>
        {said && <div className="mt-4"><Notice tone={said.tone}>{said.text}</Notice></div>}
      </form>
    </Section>
  )
}

function PasswordForm() {
  const { busy, said, run } = useAction()
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    const f = new FormData(form)
    if (f.get('new') !== f.get('again')) {
      void run(() => Promise.reject(new ApiError(400, 'The new passwords do not match.')))
      return
    }
    void run(async () => {
      await api.post('/account/password', { current: String(f.get('current')), new: String(f.get('new')) })
      form.reset()
      return 'Password changed. You are signed out everywhere else.'
    })
  }
  return (
    <Section title="Password" sub="Changing it signs you out on every other browser and device.">
      <form onSubmit={submit}>
        <Field label="Current password" name="current" type="password" autoComplete="current-password" required />
        <Field label="New password" name="new" type="password" autoComplete="new-password" required minLength={10} hint="At least 10 characters, and not a common password." />
        <Field label="New password again" name="again" type="password" autoComplete="new-password" required minLength={10} />
        <div className="mt-4"><button className={primary} disabled={busy}>{busy ? 'Changing…' : 'Change password'}</button></div>
        {said && <div className="mt-4"><Notice tone={said.tone}>{said.text}</Notice></div>}
      </form>
    </Section>
  )
}

/** Leaving ends this login's access to every workspace of the organisation. An owner or admin
 * can restore it for 90 days. The login itself stays, with any other organisation it is in. */
function Leave() {
  const { workspace } = useSession()
  const [sure, setSure] = useState(false)
  const { busy, said, run } = useAction()
  const leave = () => void run(async () => {
    await api.post('/leave')
    // A full load: the session now opens another organisation's workspace, or none.
    window.location.assign('/')
    return 'You have left.'
  })
  return (
    <Section title="Leave the organisation" sub={`You lose ${workspace.name} and every other workspace of its organisation. An owner or admin can restore you for 90 days.`}>
      <div className="mt-4 flex gap-2">
        {sure ? <>
          <button className="btn" onClick={() => setSure(false)}>Stay</button>
          <button className="btn text-(--over-fg)" disabled={busy} onClick={leave}>Leave for good</button>
        </> : <button className="btn" onClick={() => setSure(true)}>Leave…</button>}
      </div>
      {said && said.tone === 'over' && <div className="mt-4"><Notice tone="over">{said.text}</Notice></div>}
    </Section>
  )
}

export function Account() {
  const { user, workspace } = useSession()
  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="Account" sub={`Signed in as ${user.email} in ${workspace.name}.`} />
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6 max-sm:px-4 max-sm:pb-4">
        <div className="grid max-w-[520px] gap-4">
          <NameForm />
          <PasswordForm />
          <Leave />
        </div>
      </div>
    </div>
  )
}
