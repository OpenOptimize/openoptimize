import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api } from './api'
import type { Meta, Session, User, Workspace } from './types'

type Signed = { user: User; workspace: Workspace; meta: Meta | null; signOut: () => Promise<void>; setUser: (user: User) => void }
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

/** Shows first-run setup or sign-in until there is a signed-in person, then the app. */
export function SessionGate({ children, setup, signIn }: {
  children: ReactNode
  setup: (done: (s: Session) => void) => ReactNode
  signIn: (done: (s: Session) => void) => ReactNode
}) {
  const [session, setSession] = useState<Session | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [failed, setFailed] = useState(false)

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

  const setUser = useCallback((user: User) => setSession((s) => (s ? { ...s, user } : s)), [])

  if (failed) return <Centered>Cannot reach OpenOptimize. Check the server is running, then reload.</Centered>
  if (!session) return <Centered>Loading…</Centered>
  if (session.setup_needed) return <>{setup(setSession)}</>
  if (!session.user || !session.workspace) return <>{signIn(setSession)}</>
  return <Ctx.Provider value={{ user: session.user, workspace: session.workspace, meta, signOut, setUser }}>{children}</Ctx.Provider>
}

export function Centered({ children }: { children: ReactNode }) {
  return <div className="grid h-full place-items-center px-6 text-center text-[13.5px] text-muted-foreground">{children}</div>
}
