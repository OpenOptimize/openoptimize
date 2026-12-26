// One spelling of a page's address, so that a link, a stored page and the draft's own page can be
// compared however each was written. Built on the site index's key (`sites.addresses.page_key`):
// no scheme, a lower-case host, no default port, no fragment. It also folds what that key keeps
// apart and a reader would call the same page: "www.", a closing slash and campaign tags.
// Only for comparing: the address shown and linked to is always the one the page is stored under.

const CAMPAIGN = /^(utm_[^=]*|gclid|gbraid|wbraid|gad_source|srsltid|fbclid|msclkid|mc_cid|mc_eid)(=|$)/i
/** The longest address the site index keeps. A longer one is no page of the site's. */
const MAX_ADDRESS = 2000
/** A host nobody has. An address with this host came with none of its own. */
const NOWHERE = 'relative.invalid'

/**
 * The key of an address, or null for one that leads to no page (`mailto:`, or a place on the same
 * page). An address with no scheme is read as host and path, as the site index keeps them. One
 * that starts with `/`, `./`, `../` or `?` has no host: its key is its path alone, from the first "/".
 */
export function addressKey(address: string): string | null {
  const text = address.trim()
  if (!text || text.length > MAX_ADDRESS || text.startsWith('#')) return null
  // "example.com:8080/a" starts with a host and a port, "tel:123" with a scheme.
  const start = /^([a-z][a-z0-9+.-]*):(\d?)/i.exec(text)
  const scheme = start && !(start[2] && start[1]!.includes('.')) ? start[1]!.toLowerCase() : null
  if (scheme && scheme !== 'http' && scheme !== 'https') return null
  const relative = /^(\/(?!\/)|\.\.?\/|\?)/.test(text)
  const full = scheme ? text : text.startsWith('//') ? `https:${text}` : relative ? text : `https://${text}`
  let url: URL
  try {
    url = new URL(full, `https://${NOWHERE}/`)
  } catch {
    return null
  }
  const host = url.hostname.replace(/\.$/, '').replace(/^www\./, '')
  const port = url.port === '' || url.port === '80' || url.port === '443' ? '' : `:${url.port}`
  const query = url.search
    .slice(1)
    .split('&')
    .filter((part) => part && !CAMPAIGN.test(part))
    .join('&')
  const written = readable(url.pathname)
  // A loop, not /\/+$/: that takes time that grows with the square of a long run of slashes.
  let end = written.length
  while (end > 1 && written[end - 1] === '/') end--
  const path = written.slice(0, end)
  return `${host === NOWHERE ? '' : host + port}${path}${query ? `?${readable(query)}` : ''}`
}

/** Percent-encoding undone where it can be, so `%C3%A9` and `é` are one spelling. */
function readable(part: string): string {
  try {
    return decodeURI(part).normalize('NFC')
  } catch {
    return part
  }
}

/** Second parts of a two-part ending, as in ".com.au" and ".co.uk". */
const ENDINGS = new Set(['com', 'co', 'net', 'org', 'edu', 'gov', 'asn', 'id', 'ac'])
/** Hosts that give each site a name of its own in front of theirs. */
const SHARED_HOSTS = new Set(['wordpress', 'blogspot', 'myshopify', 'wixsite', 'squarespace', 'webflow', 'github', 'netlify', 'vercel'])

/** The name in an address's host: "acmeroofing" for "www.acme-roofing.com.au", "acme" for "support.acme.com". */
export function hostName(address: string): string {
  const key = addressKey(address) ?? ''
  const parts = key.slice(0, Math.max(0, key.indexOf('/'))).split(':')[0]!.split('.')
  const ending = parts.pop() ?? ''
  if (ending.length === 2 && parts.length > 1 && ENDINGS.has(parts[parts.length - 1]!)) parts.pop()
  if (parts.length > 1 && SHARED_HOSTS.has(parts[parts.length - 1]!)) parts.pop()
  return (parts.pop() ?? '').replaceAll('-', '')
}

/** Whether a key is a site's home page, which may stand in a folder for a language or country: "/", "/au", "/en-au". */
export const isHome = (key: string): boolean => /^\/([a-z]{2}([-_][a-z]{2})?)?$/i.test(pathOf(key))

/** The path of a key, for a link that names no host. */
export const pathOf = (key: string): string => key.slice(key.indexOf('/'))

export const keysOf = (addresses: string[]): Set<string> => new Set(addresses.map(addressKey).filter((k) => k !== null))
