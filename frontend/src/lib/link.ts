const SAFE = /^(https?:|mailto:|tel:)/i
const HAS_SCHEME = /^[a-z][a-z0-9+.-]*:/i

/**
 * The address a link will carry, or null when it cannot be one.
 * A bare domain gets https, an email address gets mailto, and anything that
 * could run code (javascript:, data:) is refused.
 */
export function linkAddress(typed: string): string | null {
  const text = typed.trim()
  if (!text || /\s/.test(text)) return null
  if (text.startsWith('#') || text.startsWith('/')) return text
  if (HAS_SCHEME.test(text) && !/^[^/:]+:\d/.test(text)) return SAFE.test(text) ? text : null
  if (/^[^@/]+@[^@/]+\.[^@/]+$/.test(text)) return `mailto:${text}`
  return /^[^/]+\.[^/]+/.test(text) || text.startsWith('localhost') ? `https://${text}` : null
}
