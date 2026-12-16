export type ParsedShareLink = {
  origin: string
  token: string
  canonicalUrl: string
  host: string
}

const TOKEN_PATTERN = /^[A-Za-z0-9_-]{16,128}$/
const PATH_PATTERN = /^\/s\/([A-Za-z0-9_-]+)\/?$/

/** Parse an OpenOptimize share link (`/s/<token>`) into its install origin and token. */
export function parseShareLink(raw: string): ParsedShareLink | null {
  const trimmed = raw.trim()
  if (!trimmed) return null

  let parsed: URL
  try {
    parsed = new URL(trimmed)
  } catch {
    return null
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null
  if (parsed.username || parsed.password) return null

  const match = PATH_PATTERN.exec(parsed.pathname)
  if (!match) return null

  const token = match[1]
  if (!token || !TOKEN_PATTERN.test(token)) return null

  return {
    origin: parsed.origin,
    token,
    canonicalUrl: `${parsed.origin}/s/${token}`,
    host: parsed.host,
  }
}
