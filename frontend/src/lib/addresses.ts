// Page addresses people type in, read the way the server reads them, so the list shows what will be used.
// The server checks every address again and has the last word.

/** The same for addresses that almost always give the same page: with or without www., a last slash or a fragment, over http or https. */
export function pageKey(url: string): string {
  try {
    const { hostname, port, pathname, search } = new URL(url)
    return `${hostname.replace(/^www\./, '')}${port ? `:${port}` : ''}${pathname.replace(/\/+$/, '')}${search}`
  } catch {
    return url
  }
}

// What the server refuses on sight (`added_address`). It also looks each name up when it reads the page.
const PRIVATE_NAME = /(^|\.)localhost$|\.(local|internal)$|\.home\.arpa$/

function privateIPv4([a, b]: number[]): boolean {
  return a === 0 || a === 10 || a === 127 || a! >= 224 || (a === 100 && b! >= 64 && b! < 128) || (a === 169 && b === 254) || (a === 172 && b! >= 16 && b! < 32) || (a === 192 && b === 168)
}

/** Whether a host, as the browser spells it, plainly is not on the public web. */
function isPrivate(host: string): boolean {
  if (host.startsWith('[')) {
    const mapped = /^\[::ffff:([0-9a-f]+):[0-9a-f]+\]$/.exec(host)
    if (mapped) { const high = parseInt(mapped[1]!, 16); return privateIPv4([high >> 8, high & 255]) }
    // Public addresses are 2000::/3. The rest is loopback, private, link-local, multicast or unused.
    return !/^\[[23][0-9a-f]{3}:/.test(host)
  }
  if (/^\d+(\.\d+){3}$/.test(host)) return privateIPv4(host.split('.').map(Number))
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

/** What was typed, sorted into new pages, pages `listed` already has, and text that is not an address. */
export function readAddresses(text: string, listed: string[]): { added: string[]; repeats: string[]; wrong: string[] } {
  const known = new Map([...listed].reverse().map((url) => [pageKey(url), url]))
  const out = { added: [] as string[], repeats: [] as string[], wrong: [] as string[] }
  for (const word of text.split(/\s+/).map((w) => w.replace(/,+$/, '')).filter(Boolean)) {
    const url = address(word)
    if (!url) { out.wrong.push(word); continue }
    const same = known.get(pageKey(url))
    if (same) { if (![...out.added, ...out.repeats].includes(same)) out.repeats.push(same); continue }
    known.set(pageKey(url), url)
    out.added.push(url)
  }
  return out
}
