/**
 * Signing out takes the screen away and forgets what this browser kept, so whatever is still to be
 * saved goes first. Each open screen says whether it is safe to go, and is told once it has happened.
 */
export type SignOutCheck = { ready: () => Promise<boolean>; done: () => void }
const checks = new Set<SignOutCheck>()

export function beforeSignOut(check: SignOutCheck): () => void {
  checks.add(check)
  return () => { checks.delete(check) }
}

export async function readyToSignOut(): Promise<boolean> {
  for (const check of [...checks]) if (!(await check.ready())) return false
  return true
}

export const signedOut = () => checks.forEach((check) => check.done())
