import { useState, type FormEvent } from 'react'
import { Check, Copy, Mail, UserPlus } from 'lucide-react'
import { Head, Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { ago, initials } from '@/lib/format'
import { ROLES, roleLabel } from '@/lib/roles'
import type { MadeInvite, MadeLink, People as PeopleData, Person, Role } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { useSignedIn } from '@/lib/session'

const primary = 'flex h-8 flex-none items-center gap-2 whitespace-nowrap rounded-[10px] bg-primary px-3.5 font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-40'

function until(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
}

/** Sends the link by email once per click. A failure is shown, never retried behind the owner's back. */
type Emailer = () => Promise<{ to: string }>

/** A link shown once, ready to copy and send by whatever means the owner likes.
 * `onSending` lets the dialog stay open while an email is on its way, so a failure is not lost with it. */
function OneTimeLink({ url, expires, what, email, onSending }: { url: string; expires: string; what: string; email?: Emailer; onSending?: (s: boolean) => void }) {
  const [copied, setCopied] = useState(false)
  const [sending, setSending] = useState(false)
  const [sentTo, setSentTo] = useState('')
  const [failed, setFailed] = useState('')
  const copy = async () => {
    await navigator.clipboard.writeText(url)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1800)
  }
  const send = async () => {
    if (!email) return
    setSending(true)
    onSending?.(true)
    setFailed('')
    try {
      setSentTo((await email()).to)
    } catch (err) {
      setFailed(err instanceof ApiError ? err.message : 'The email could not be sent. Copy the link and send it yourself.')
    }
    setSending(false)
    onSending?.(false)
  }
  return (
    <div className="grid gap-2">
      <div className="flex items-center gap-2">
        <Input readOnly value={url} aria-label={what} onFocus={(e) => e.currentTarget.select()} className="h-9 font-mono text-[12.5px]" />
        <button type="button" className="btn" onClick={() => void copy()}>{copied ? <><Check className="size-4 text-good" />Copied</> : <><Copy className="size-4" />Copy</>}</button>
        {email && <button type="button" className="btn whitespace-nowrap" disabled={sending || sentTo !== ''} onClick={() => void send()}>{sentTo ? <><Check className="size-4 text-good" />Sent</> : <><Mail className="size-4" />{sending ? 'Sending…' : 'Send by email'}</>}</button>}
      </div>
      {sentTo && <p className="text-[12.5px]" role="status">Emailed to {sentTo}.</p>}
      {failed && <Notice tone="over">{failed}</Notice>}
      <p className="text-[12.5px] text-muted-foreground">{email
        ? <>Works once, until {until(expires)}. You will not see this link again.</>
        : <>Works once, until {until(expires)}. Send it yourself: OpenOptimize does not send email. You will not see this link again.</>}</p>
    </div>
  )
}

/** Only an owner gives or takes the owner role, so an admin is offered the other four. */
function RolePicker({ value, onChange, canOwn, label, disabled }: { value: Role; onChange: (r: Role) => void; canOwn: boolean; label: string; disabled?: boolean }) {
  const offered = ROLES.filter((r) => canOwn || r.role !== 'owner' || r.role === value)
  return (
    <select aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as Role)} className="h-8 w-[130px] rounded-lg border bg-transparent px-2 text-foreground disabled:opacity-60">
      {offered.map((r) => <option key={r.role} value={r.role} disabled={!canOwn && r.role === 'owner'}>{r.label}</option>)}
    </select>
  )
}

function InviteDialog({ open, onOpenChange, onMade, canEmail, canOwn }: { open: boolean; onOpenChange: (o: boolean) => void; onMade: () => void; canEmail: boolean; canOwn: boolean }) {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('member')
  const [made, setMade] = useState<MadeInvite | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sending, setSending] = useState(false)

  const reset = (o: boolean) => {
    if (!o && sending) return
    if (!o) { setEmail(''); setRole('member'); setMade(null); setError('') }
    onOpenChange(o)
  }
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      setMade(await api.post<MadeInvite>('/invites', { email, role }))
      onMade()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }

  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Invite someone</DialogTitle>
          <DialogDescription className="text-[13.5px]">Make a link, then send it to them. It lets them join this workspace.</DialogDescription>
        </DialogHeader>
        {made ? (
          <>
            <OneTimeLink url={`${window.location.origin}/invite/${made.token}`} expires={made.expires} what="Invite link"
              email={canEmail ? () => api.post<{ to: string }>(`/invites/${made.invite.id}/email`, { token: made.token }) : undefined} onSending={setSending} />
            <button type="button" className="btn ml-auto" disabled={sending} onClick={() => reset(false)}>Done</button>
          </>
        ) : (
          <form onSubmit={(e) => void submit(e)} className="grid gap-3">
            <label className="grid gap-1.5">
              <span className="font-medium">Email</span>
              <Input type="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} className="h-9" />
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <RolePicker value={role} onChange={setRole} canOwn={canOwn} label="Role" />
              <button disabled={busy} className={`ml-auto ${primary}`}>Make invite link</button>
            </div>
            <p className="text-[12.5px] text-muted-foreground">{ROLES.find((r) => r.role === role)?.about}</p>
            {error && <Notice tone="over">{error}</Notice>}
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

function ResetDialog({ person, onClose, canEmail }: { person: Person | null; onClose: () => void; canEmail: boolean }) {
  const [made, setMade] = useState<MadeLink | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sending, setSending] = useState(false)
  const close = () => { if (sending) return; setMade(null); setError(''); onClose() }
  const make = async () => {
    if (!person) return
    setBusy(true)
    setError('')
    try {
      setMade(await api.post<MadeLink>(`/people/${person.id}/reset-link`))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    }
    setBusy(false)
  }
  return (
    <Dialog open={person !== null} onOpenChange={(o) => { if (!o) close() }}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Reset {person?.name || person?.email}'s password</DialogTitle>
          <DialogDescription className="text-[13.5px]">Make a link that lets them set a new password. The current one works until then.</DialogDescription>
        </DialogHeader>
        {made && person ? <OneTimeLink url={`${window.location.origin}/reset/${made.token}`} expires={made.expires} what="Reset link"
          email={canEmail ? () => api.post<{ to: string }>(`/people/${person.id}/reset-link/email`, { token: made.token }) : undefined} onSending={setSending} />
          : <button type="button" disabled={busy} className={`ml-auto ${primary}`} onClick={() => void make()}>Make reset link</button>}
        {error && <Notice tone="over">{error}</Notice>}
      </DialogContent>
    </Dialog>
  )
}

export function People() {
  const { data, error, loading, reload } = useLoad(() => api.get<PeopleData>('/people'), [])
  const [inviting, setInviting] = useState(false)
  const [resetting, setResetting] = useState<Person | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const [problem, setProblem] = useState('')
  const signedIn = useSignedIn()
  const manage = data?.can_manage ?? false
  const canOwn = data?.can_own ?? false
  // An admin can't change, remove or reset an owner: only another owner can.
  const reaches = (role: Role) => manage && (canOwn || role !== 'owner')

  const act = async (work: () => Promise<unknown>, mine = false) => {
    setProblem('')
    try {
      await work()
      // Their own role changed: the whole app goes by the new one, not only this list.
      if (mine) await signedIn?.refresh().catch(() => undefined)
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : 'Something went wrong. Try again.')
    }
    await reload()
  }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="People" sub={manage ? 'Owners and admins can open every workspace in the organization.' : 'Ask an owner or admin to invite someone or change a role.'}>
        {manage && <button className={primary} onClick={() => setInviting(true)}><UserPlus className="size-4" />Invite</button>}
      </Head>
      {(error || problem) && <div className="mx-6 mb-3 max-sm:mx-4"><Notice tone="over">{problem || error?.message}</Notice></div>}
      {/* Keep column widths readable and scroll sideways on narrow windows, matching the briefs list. */}
      <div tabIndex={0} role="region" aria-label="Workspace people" className="min-h-0 flex-1 overflow-auto px-3 pb-4 outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
        <div className={manage ? 'sm:min-w-[780px]' : 'sm:min-w-[540px]'}>
          <div className="flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground max-sm:hidden">
            <span className="flex-1">Person</span><span className="w-[150px] flex-none">Role</span><span className="w-[120px] flex-none">Joined</span>{manage && <span className="w-[230px] flex-none" />}
          </div>
          {data?.members.map((p) => {
            const me = p.id === data.me
            const mine = reaches(p.role)
            return (
              <div key={p.id} className="flex h-14 items-center gap-4 rounded-[10px] px-3 hover:bg-muted max-sm:h-auto max-sm:flex-wrap max-sm:gap-x-2 max-sm:gap-y-2.5 max-sm:py-3">
                <span className="flex min-w-0 flex-1 items-center gap-3 max-sm:basis-full">
                  <span className="grid size-8 flex-none place-items-center rounded-full bg-accent text-[12px] font-semibold">{initials(p.name || p.email)}</span>
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{p.name || p.email}{me && <span className="font-normal text-muted-foreground"> (you)</span>}</span>
                    <span className="block truncate text-[12.5px] text-muted-foreground">{p.email}</span>
                  </span>
                </span>
                <span className="w-[150px] flex-none max-sm:w-auto">
                  {mine ? <RolePicker value={p.role} canOwn={canOwn} label={`Role for ${p.name || p.email}`} onChange={(role) => { if (role !== p.role) void act(() => api.patch(`/people/${p.id}`, { role }), me) }} />
                    : <span className="tag">{roleLabel(p.role)}</span>}
                </span>
                <span className="w-[120px] flex-none text-muted-foreground max-sm:hidden">{ago(p.joined)}</span>
                {manage && (
                  <span className="flex w-[230px] flex-none items-center justify-end gap-1.5 max-sm:ml-auto max-sm:w-auto">
                    {!me && mine && (removing === p.id ? (
                      <>
                        <button className="btn" onClick={() => setRemoving(null)}>Keep</button>
                        <button className="btn text-(--over-fg)" onClick={() => { setRemoving(null); void act(() => api.delete(`/people/${p.id}`)) }}>Remove {p.name || 'them'}</button>
                      </>
                    ) : (
                      <>
                        <button className="btn" onClick={() => setResetting(p)}>Reset password</button>
                        <button className="btn" onClick={() => setRemoving(p.id)}>Remove</button>
                      </>
                    ))}
                  </span>
                )}
              </div>
            )
          })}

          {manage && data && data.removed.length > 0 && (
            <>
              <div className="mt-6 flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground">
                <span className="flex-1">Removed from the organization</span><span className="w-[150px] flex-none max-sm:hidden">Role they had</span><span className="w-[120px] flex-none max-sm:hidden">Restore until</span><span className="w-[230px] flex-none max-sm:hidden" />
              </div>
              {data.removed.map((p) => (
                <div key={p.id} className="flex h-12 items-center gap-4 rounded-[10px] px-3 hover:bg-muted max-sm:h-auto max-sm:flex-wrap max-sm:gap-x-2 max-sm:gap-y-2 max-sm:py-3">
                  <span className="min-w-0 flex-1 max-sm:basis-full">
                    <span className="block truncate">{p.name || p.email}</span>
                    {p.name && <span className="block truncate text-[12.5px] text-muted-foreground">{p.email}</span>}
                  </span>
                  <span className="w-[150px] flex-none max-sm:w-auto"><span className="tag">{roleLabel(p.role)}</span></span>
                  <span className="w-[120px] flex-none text-muted-foreground max-sm:w-auto"><span className="sm:hidden">until </span>{until(p.restore_until)}</span>
                  <span className="flex w-[230px] flex-none justify-end max-sm:ml-auto max-sm:w-auto">{reaches(p.role) && <button className="btn" onClick={() => void act(() => api.post(`/people/${p.id}/restore`))}>Restore</button>}</span>
                </div>
              ))}
            </>
          )}

          {manage && data && data.invites.length > 0 && (
            <>
              <div className="mt-6 flex h-9 items-center gap-4 px-3 text-[12.5px] text-muted-foreground">
                <span className="flex-1">Invited, not joined yet</span><span className="w-[150px] flex-none max-sm:hidden">Role</span><span className="w-[120px] flex-none max-sm:hidden">Link works until</span><span className="w-[230px] flex-none max-sm:hidden" />
              </div>
              {data.invites.map((i) => (
                <div key={i.id} className="flex h-12 items-center gap-4 rounded-[10px] px-3 hover:bg-muted max-sm:h-auto max-sm:flex-wrap max-sm:gap-x-2 max-sm:gap-y-2 max-sm:py-3">
                  <span className="min-w-0 flex-1 truncate max-sm:basis-full">{i.email}</span>
                  <span className="w-[150px] flex-none max-sm:w-auto"><span className="tag">{roleLabel(i.role)}</span></span>
                  <span className="w-[120px] flex-none text-muted-foreground max-sm:w-auto"><span className="sm:hidden">until </span>{until(i.expires)}</span>
                  <span className="flex w-[230px] flex-none justify-end max-sm:ml-auto max-sm:w-auto">{reaches(i.role) && <button className="btn" onClick={() => void act(() => api.delete(`/invites/${i.id}`))}>Cancel invite</button>}</span>
                </div>
              ))}
            </>
          )}
        </div>
        {!loading && !data && !error && <p className="px-6 py-16 text-center text-muted-foreground">Loading…</p>}
      </div>
      {manage && <InviteDialog open={inviting} onOpenChange={setInviting} onMade={() => void reload()} canEmail={data?.can_email ?? false} canOwn={canOwn} />}
      {manage && <ResetDialog person={resetting} onClose={() => setResetting(null)} canEmail={data?.can_email ?? false} />}
    </div>
  )
}
