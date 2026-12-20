// One small door to the backend. Every write carries Django's CSRF token.

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Where the month stands against its budget, sent when paid work could take it over (decision 0050). */
export type BudgetStanding = {
  month: string
  budget: number | null
  spent: number
  left: number | null
  estimate: number
  can_go_ahead: boolean
}

/** Paid work the monthly budget asked about. It has not started. */
export class OverBudget extends ApiError {
  standing: BudgetStanding
  constructor(message: string, standing: BudgetStanding) {
    super(409, message)
    this.standing = standing
  }
}

/** Answers whether to go ahead. Set by the signed-in app, which shows the question. */
type Asker = (standing: BudgetStanding) => Promise<boolean>
let asker: Asker | null = null
export function onOverBudget(ask: Asker | null): void {
  asker = ask
}

export const NOT_STARTED_OVER_BUDGET = 'Not started: it could take the workspace over its monthly budget.'

/** The same address with the go-ahead for going over the budget. */
export function overBudget(path: string): string {
  return `${path}${path.includes('?') ? '&' : '?'}over_budget=true`
}

/** Ask whether to go ahead, then send it again with the go-ahead or say it did not start. */
export async function askOverBudget<T>(error: OverBudget, again: () => Promise<T>): Promise<T> {
  if (asker && await asker(error.standing) && error.standing.can_go_ahead) return again()
  throw new ApiError(409, NOT_STARTED_OVER_BUDGET)
}

function csrfToken(): string {
  const found = document.cookie.split('; ').find((c) => c.startsWith('csrftoken='))
  return found ? decodeURIComponent(found.slice('csrftoken='.length)) : ''
}

/** The workspace this tab shows. Every write names it, and the server refuses the write if
 * the session has since moved to another workspace (another tab, or access ended). */
let shownWorkspace: string | null = null
export const WORKSPACE_MOVED = 'openoptimize:workspace-moved'

/** A 412 means the session moved to another workspace in another tab: the session layer offers
 * to come back, and whatever was refused (an unsaved draft, say) is kept and sent again. */
/** The session works in this tab's workspace again: what was held back can be sent. */
export const WORKSPACE_BACK = 'openoptimize:workspace-back'

function movedOn(status: number) {
  if (status === 412) window.dispatchEvent(new Event(WORKSPACE_MOVED))
}
export function showingWorkspace(id: string | null) {
  shownWorkspace = id
}

function shownHeader(): Record<string, string> {
  return shownWorkspace ? { 'X-Workspace': shownWorkspace } : {}
}

function writeHeaders(): Record<string, string> {
  return { 'X-CSRFToken': csrfToken(), ...shownHeader() }
}

async function request<T>(method: string, path: string, body?: unknown, ask = true): Promise<T> {
  try {
    return await send<T>(method, path, body)
  } catch (e) {
    if (!(e instanceof OverBudget) || !ask) throw e
    return askOverBudget(e, () => send<T>(method, overBudget(path), body))
  }
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  // Reads name the workspace too, so a tab never shows another workspace's data as its own.
  const headers: Record<string, string> = { Accept: 'application/json', ...(method !== 'GET' ? writeHeaders() : shownHeader()) }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      credentials: 'same-origin',
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'Cannot reach OpenOptimize. Check your connection.')
  }
  if (response.status === 204) return undefined as T
  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail
    const message = typeof detail === 'string' ? detail : 'Something went wrong. Try again.'
    movedOn(response.status)
    const standing = (data as { budget?: BudgetStanding } | null)?.budget
    if (response.status === 409 && standing && typeof standing.estimate === 'number') throw new OverBudget(message, standing)
    throw new ApiError(response.status, message)
  }
  return data as T
}

/** Send one file. The browser sets the multipart type and boundary itself. */
async function upload<T>(path: string, file: File): Promise<T> {
  const body = new FormData()
  body.append('file', file)
  let response: Response
  try {
    response = await fetch(`/api${path}`, { method: 'POST', headers: { Accept: 'application/json', ...writeHeaders() }, credentials: 'same-origin', body })
  } catch {
    throw new ApiError(0, 'Cannot reach OpenOptimize. Check your connection.')
  }
  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    movedOn(response.status)
    const detail = (data as { detail?: unknown } | null)?.detail
    throw new ApiError(response.status, typeof detail === 'string' ? detail : 'That image could not be uploaded. Try again.')
  }
  return data as T
}

export const api = {
  upload,
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body?: unknown) => request<T>('POST', path, body),
  /** A post that throws OverBudget instead of asking, for a caller that times its requests. */
  postUnasked: <T>(path: string, body?: unknown) => request<T>('POST', path, body, false),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, body),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body),
  delete: <T>(path: string) => request<T>('DELETE', path),
}
