// Page addresses people type in, read the way the server reads them, so the list shows what will be used.
// The server checks every address again and has the last word.

/** The same for addresses that almost always give the same page: with or without www., a last slash or a fragment, over http or https. */
export function pageKey(url: string): string {
  try {
    const { hostname, port, pathname, search } = new URL(url)
    return `${hostname.replace(/^www\./, '')}${['', '80', '443'].includes(port) ? '' : `:${port}`}${pathname.replace(/\/+$/, '')}${search}`
  } catch {
    return url
  }
}

// What the server refuses on sight (`added_address`). It also looks each name up when it reads the page.
const PRIVATE_NAME = /(^|\.)localhost$|\.(local|internal)$|\.home\.arpa$/

// The networks the server's `is_public` refuses: private, reserved, kept for examples, or multicast.
const PRIVATE_IPV4 = ['0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '168.63.129.16/32', '169.254.0.0/16', '172.16.0.0/12', '192.0.0.0/24', '192.0.2.0/24', '192.168.0.0/16', '198.18.0.0/15', '198.51.100.0/24', '203.0.113.0/24', '224.0.0.0/3']
  .map((network) => { const [from, bits] = network.split('/'); return { from: number(from!), size: 2 ** (32 - Number(bits)) } })
// Of the public range, 2000::/3: protocol assignments, examples and tunnels.
const PRIVATE_IPV6 = /^\[(2001:(1?[0-9a-f]{1,2}|db8)?:|2002:|3fff:([0-9a-f]{1,3})?:)/

function number(ipv4: string): number {
  return ipv4.split('.').reduce((sum, part) => sum * 256 + Number(part), 0)
}

function privateIPv4(ip: number): boolean {
  return PRIVATE_IPV4.some(({ from, size }) => ip >= from && ip < from + size)
}

/** Whether a host, as the browser spells it, plainly is not on the public web. */
function isPrivate(host: string): boolean {
  if (host.startsWith('[')) {
    const mapped = /^\[::ffff:([0-9a-f]+):([0-9a-f]+)\]$/.exec(host)
    if (mapped) return privateIPv4(parseInt(mapped[1]!, 16) * 65536 + parseInt(mapped[2]!, 16))
    // Public addresses are 2000::/3. The rest is loopback, private, link-local, multicast or unused.
    return !/^\[[23][0-9a-f]{3}:/.test(host) || PRIVATE_IPV6.test(host)
  }
  if (/^\d+(\.\d+){3}$/.test(host)) return privateIPv4(number(host))
  const name = host.replace(/\.$/, '')
  return !name.includes('.') || PRIVATE_NAME.test(name)
}

/** One address as typed, `https://` added when it has no scheme. Null when it cannot be a public web page. */
function address(text: string): string | null {
  try {
    const url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`)
    if (!/^https?:$/.test(url.protocol) || url.username || url.password || !['', '80', '443'].includes(url.port) || isPrivate(url.hostname)) return null
    url.hash = ''
    return url.href
  } catch {
    return null
  }
}

/** The longest address the server takes (`MAX_ADDRESS`). */
export const MAX_ADDRESS = 2048

/** What was typed, sorted into new pages, pages `listed` already has, text that is not an address, and addresses too long to take. */
export function readAddresses(text: string, listed: string[]): { added: string[]; repeats: string[]; wrong: string[]; long: string[] } {
  const known = new Map([...listed].reverse().map((url) => [pageKey(url), url]))
  const out = { added: [] as string[], repeats: [] as string[], wrong: [] as string[], long: [] as string[] }
  for (const word of text.split(/\s+/).map((w) => w.replace(/,+$/, '')).filter(Boolean)) {
    const url = address(word)
    if (!url) { out.wrong.push(word); continue }
    if (url.length > MAX_ADDRESS) { out.long.push(word); continue }
    const same = known.get(pageKey(url))
    if (same) { if (![...out.added, ...out.repeats].includes(same)) out.repeats.push(same); continue }
    known.set(pageKey(url), url)
    out.added.push(url)
  }
  return out
}
