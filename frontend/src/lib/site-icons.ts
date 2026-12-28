/** How long to wait before asking for icons again, or null to stop. The server says when no more are on
 * their way, and does so within two minutes; the count is only there in case it never does. */
export function nextLook(waiting: boolean, looks: number): number | null {
  if (!waiting || looks >= 40) return null
  return looks <= 6 ? 2000 : 5000
}

/** A site's host as icons are kept under: no leading www or closing dot, whatever kind of address it is read from. */
export function hostOf(site: string): string {
  try {
    return new URL(/^https?:\/\//i.test(site) ? site : `https://${site}`).hostname.replace(/^www\./, '').replace(/\.+$/, '')
  } catch {
    return ''
  }
}

// The parts of a country's domains that say what kind of site it is, not whose: the "com" of example.com.au.
const KINDS = new Set(['com', 'co', 'net', 'org', 'gov', 'edu', 'ac', 'asn', 'id', 'or', 'ne', 'go'])

/** Two letters to tell a site by: from the name it was registered under, not a subdomain. */
export function siteLetters(site: string): string {
  const parts = hostOf(site).split('.')
  if (parts.length > 1) parts.pop()
  if (parts.length > 1 && KINDS.has(parts.at(-1)!)) parts.pop()
  return parts.at(-1)!.replace(/^xn--/, '').replace(/[^\p{L}\p{N}]/gu, '').slice(0, 2).toUpperCase()
}
