import type { ParsedShareLink } from './share-link'
import type { PageMeta } from '@openoptimize/scorer'
import type { SavedDraftResponse, SharedBriefResponse, TiptapNode } from './types'

export class AddonApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function readDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string' && body.detail.trim()) return body.detail
  } catch {
    // Response was not JSON; fall back to status-specific copy.
  }
  return ''
}

export async function fetchSharedBrief(link: ParsedShareLink): Promise<SharedBriefResponse> {
  let response: Response
  try {
    response = await fetch(`${link.origin}/api/shared/${link.token}`, {
      method: 'GET',
      credentials: 'omit',
    })
  } catch {
    throw new AddonApiError(
      0,
      `Could not reach ${link.host}. Check the address and that this install allows add-on access.`,
    )
  }

  if (response.status === 404) {
    throw new AddonApiError(404, 'This share link is no longer active. Ask for a new one.')
  }
  if (!response.ok) {
    const detail = await readDetail(response)
    throw new AddonApiError(response.status, detail || `Server answered with status ${response.status}.`)
  }
  return (await response.json()) as SharedBriefResponse
}

export async function syncSharedDraft(
  link: ParsedShareLink,
  doc: TiptapNode,
  revision: number,
  meta: PageMeta,
): Promise<SavedDraftResponse> {
  let response: Response
  try {
    response = await fetch(`${link.origin}/api/shared/${link.token}/draft`, {
      method: 'PUT',
      credentials: 'omit',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ doc, revision, seo_title: meta.title, description: meta.description }),
    })
  } catch {
    throw new AddonApiError(
      0,
      `Could not reach ${link.host} to save. Your live score here is unaffected.`,
    )
  }

  if (response.status === 409) {
    throw new AddonApiError(
      409,
      'This draft was changed in OpenOptimize since you loaded it.',
    )
  }
  if (response.status === 403) {
    throw new AddonApiError(403, 'This link is view only, so it cannot update the draft.')
  }
  if (response.status === 404) {
    throw new AddonApiError(404, 'This share link is no longer active. Ask for a new one.')
  }
  if (!response.ok) {
    const detail = await readDetail(response)
    throw new AddonApiError(response.status, detail || `Could not save (status ${response.status}).`)
  }
  return (await response.json()) as SavedDraftResponse
}
