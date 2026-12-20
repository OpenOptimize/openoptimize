import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, showingWorkspace, WORKSPACE_BACK, WORKSPACE_MOVED } from './api'
import { allows, type Action } from './roles'
import type { Meta, Session, User, Workspace } from './types'

type Signed = {
  user: User
  workspace: Workspace
  meta: Meta | null
  signOut: () => Promise<void>
  setUser: (user: User) => void
  /** Whether this person's role in the workspace allows `action`. The server checks again. */
  can: (action: Action) => boolean
  /** Work in another workspace this login can open: one a guest was given a brief in. */
  switchTo: (workspaceId: string) => Promise<void>
  /** Ask the server again who this is and what their role is: after changing their own role, say. */
  refresh: () => Promise<void>
}
const Ctx = createContext<Signed | null>(null)

export function useSession(): Signed {
  const value = useContext(Ctx)
  if (!value) throw new Error('useSession outside SessionGate')
  return value
}

/** The signed-in person and workspace, or null outside the signed-in app. */
export function useSignedIn(): Signed | null {
  return useContext(Ctx)
}

/** What the person's role allows, for screens that also render on their own (in tests). With
 * no session it offers everything, and the server still refuses what the role does not allow. */
export function useCan(): (action: Action) => boolean {
  return useContext(Ctx)?.can ?? everything
}
const everything = () => true

/** Shows first-run setup or sign-in until there is a signed-in person, then the app. */
export function SessionGate({ children, setup, signIn }: {
  children: ReactNode
  setup: (done: (s: Session) => void) => ReactNode
  signIn: (done: (s: Session) => void) => ReactNode
}) {
  const [session, setSession] = useState<Session | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [failed, setFailed] = useState(false)
  // A write was refused because another tab moved the session to another workspace.
  const [moved, setMoved] = useState(false)
  const [comeBack, setComeBack] = useState({ busy: false, error: '' })
  useEffect(() => {
    const show = () => setMoved(true)
    window.addEventListener(WORKSPACE_MOVED, show)
    return () => window.removeEventListener(WORKSPACE_MOVED, show)
  }, [])

  useEffect(() => {
    api.get<Session>('/session').then(setSession, () => setFailed(true))
  }, [])
  useEffect(() => {
    if (session?.user) api.get<Meta>('/meta').then(setMeta, () => setMeta(null))
  }, [session?.user])

  const signOut = useCallback(async () => {
    await api.post('/logout')
    setSession(await api.get<Session>('/session'))
  }, [])

  const refresh = useCallback(async () => {
    setSession(await api.get<Session>('/session'))
  }, [])
  const setUser = useCallback((user: User) => setSession((s) => (s ? { ...s, user } : s)), [])
  const switchTo = useCallback(async (workspaceId: string) => {
    setSession(await api.post<Session>('/session/workspace', { workspace: workspaceId }))
  }, [])
  const role = session?.workspace?.role
  // Set during render, so the first write from the screens below already names it.
  showingWorkspace(session?.workspace?.id ?? null)
  const can = useCallback((action: Action) => (role ? allows(role, action) : false), [role])

  if (failed) return <Centered>Cannot reach OpenOptimize. Check the server is running, then reload.</Centered>
  if (!session) return <Centered>Loading…</Centered>
  if (session.setup_needed) return <>{setup(setSession)}</>
  if (!session.user) return <>{signIn(setSession)}</>
  if (!session.workspace) return <NoWorkspace email={session.user.email} signOut={signOut} />
  const here = session.workspace
  return (
    <Ctx.Provider value={{ user: session.user, workspace: here, meta, signOut, setUser, can, switchTo, refresh }}>
      {moved && (
        <div role="alert" className="fixed inset-x-0 top-3 z-50 mx-auto flex w-fit max-w-[calc(100%-24px)] items-center gap-3 rounded-[10px] bg-(--over-bg) px-4 py-2.5 text-(--over-fg)">
          <span>
            Another tab is working in a different workspace, so changes here are not being saved.
            {comeBack.error && <> {comeBack.error}</>}
          </span>
          <button
            type="button"
            className="btn"
            disabled={comeBack.busy}
            onClick={() => {
              setComeBack({ busy: true, error: '' })
              // A failure leaves the page as it is, with what was typed, to try again.
              switchTo(here.id).then(
                () => {
                  setComeBack({ busy: false, error: '' })
                  setMoved(false)
                  window.dispatchEvent(new Event(WORKSPACE_BACK))
                },
                (e: unknown) => setComeBack({ busy: false, error: e instanceof Error ? e.message : 'Try again.' }),
              )
            }}
          >
            Work in {here.name} again
          </button>
        </div>
      )}
      {children}
    </Ctx.Provider>
  )
}

/** Signed in, but no workspace is open to this login: everything it had was taken away. */
function NoWorkspace({ email, signOut }: { email: string; signOut: () => Promise<void> }) {
  return (
    <Centered>
      <div className="grid max-w-[380px] gap-3">
        <p className="text-foreground">{email} is not in any workspace now.</p>
        <p>Ask an owner or admin to invite you again, then open their link.</p>
        <button className="btn mx-auto" onClick={() => void signOut()}>Sign out</button>
      </div>
    </Centered>
  )
}

export function Centered({ children }: { children: ReactNode }) {
  return <div className="grid h-full place-items-center px-6 text-center text-[13.5px] text-muted-foreground">{children}</div>
}
