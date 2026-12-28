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

/** One address as typed, `https://` added when it has no scheme. Null when it cannot be a public web page. */
function address(text: string): string | null {
  try {
    const url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`)
    if (!/^https?:$/.test(url.protocol) || url.username || url.password || url.port || !url.hostname.includes('.')) return null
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
    if (same) { if (!out.added.includes(same)) out.repeats.push(same); continue }
    known.set(pageKey(url), url)
    out.added.push(url)
  }
  return out
}
