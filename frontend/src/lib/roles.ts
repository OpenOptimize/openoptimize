import type { Role } from './types'

/** What each role may do, as the server decides it (backend/accounts/access.py, decision 0051).
 * The screens use this only to hide what would be refused: the server checks every request. */
export type Action = 'see' | 'see_all' | 'read' | 'write' | 'change' | 'manage' | 'own'

const ALLOWED: Record<Role, Action[]> = {
  owner: ['see', 'see_all', 'read', 'write', 'change', 'manage', 'own'],
  admin: ['see', 'see_all', 'read', 'write', 'change', 'manage'],
  member: ['see', 'see_all', 'read', 'write', 'change'],
  viewer: ['see', 'see_all', 'read'],
  // Reading and writing only the briefs assigned to them.
  guest: ['see', 'read', 'write'],
}

export function allows(role: Role, action: Action): boolean {
  return ALLOWED[role].includes(action)
}

export const ROLES: { role: Role; label: string; about: string }[] = [
  { role: 'owner', label: 'Owner', about: 'Everything, in every workspace of the organization. There can be several.' },
  { role: 'admin', label: 'Admin', about: 'Can do everything except manage owners and delete workspaces.' },
  { role: 'member', label: 'Member', about: 'Can use every brief in this workspace. Can’t manage people, settings or the API.' },
  { role: 'viewer', label: 'Viewer', about: 'Reads every brief in this workspace. Changes nothing.' },
  { role: 'guest', label: 'Guest', about: 'Reads and writes only the briefs given to them.' },
]

export function roleLabel(role: Role): string {
  return ROLES.find((r) => r.role === role)?.label ?? role
}
