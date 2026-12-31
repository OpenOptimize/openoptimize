import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, ApiError, showingWorkspace, WORKSPACE_MOVED, type MovedDetail } from './api'
import { allows, type Action } from './roles'
import { readyToSignOut, signedOut } from './before-sign-out'
import { forgetAllWriting } from './kept-writing'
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
  // Another tab moved the session to another workspace: this tab stops until it is reloaded.
  // `to` is where the session went, once known; `upload` whether an image upload was dropped.
  const [moved, setMoved] = useState<{ to: string | null; upload: boolean } | null>(null)
  const [reloading, setReloading] = useState({ busy: false, error: '' })
  useEffect(() => {
    const show = (e: Event) => {
      const upload = (e as CustomEvent<MovedDetail>).detail?.upload ?? false
      setMoved((m) => ({ to: m?.to ?? null, upload: (m?.upload ?? false) || upload }))
      // Only to name it: this tab keeps showing its own workspace.
      api.get<Session>('/session').then(
        (now) => setMoved((m) => (m ? { ...m, to: now.workspace?.name ?? null } : m)),
        () => undefined,
      )
    }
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
    if (!(await readyToSignOut())) return
    try {
      await api.post('/logout')
    } catch (e) {
      // A session that has already ended is signed out: what this browser kept still has to go.
      if (!(e instanceof ApiError && e.status === 401)) {
        window.alert('You are still signed in, because signing out didn’t work. Check your connection, then try again.')
        return
      }
    }
    signedOut()
    forgetAllWriting()
    await api.get<Session>('/session').then(setSession, () => setFailed(true))
  }, [])

  const refresh = useCallback(async () => {
    const now = await api.get<Session>('/session')
    // Only the role in this tab's workspace: a session another tab moved elsewhere never
    // moves this tab with it.
    setSession((was) => (was?.workspace && now.workspace?.id !== was.workspace.id ? was : now))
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
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 px-4">
          <div role="alertdialog" aria-modal="true" aria-labelledby="moved-title" className="card grid max-w-[420px] gap-3 p-5 text-[13.5px]">
            <p id="moved-title" className="font-medium text-foreground">
              You switched to {moved.to ?? 'another workspace'} in another tab. Reload to keep working in {here.name}.
            </p>
            <p className="text-muted-foreground">
              Nothing more is saved from this tab until you reload. Writing in a brief that was not saved yet is kept in this browser and offered back when you open the brief again.
              {moved.upload && ' An image that was uploading was not saved: add it again after the reload.'}
            </p>
            {reloading.error && <p className="text-over">{reloading.error}</p>}
            <button
              type="button"
              autoFocus
              className="btn ml-auto"
              disabled={reloading.busy}
              onClick={() => {
                setReloading({ busy: true, error: '' })
                api.workBackIn(here.id).then(
                  () => window.location.reload(),
                  (e: unknown) => {
                    // This workspace is no longer open to them (access ended, or it was deleted):
                    // the reload opens the one they have now.
                    if (e instanceof ApiError && (e.status === 403 || e.status === 404)) window.location.reload()
                    else setReloading({ busy: false, error: e instanceof Error ? e.message : 'Try again.' })
                  },
                )
              }}
            >
              Reload
            </button>
          </div>
        </div>
      )}
      <div className="contents" inert={moved !== null}>
        {children}
      </div>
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
