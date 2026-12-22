// Which addresses are this install's own images. The backend has put the ones it knows back to
// `/api/uploads/<uuid>`, but it reads an address its own way. This reads it the way a browser
// does, with the same parser, so what is written out is never an image's key by another spelling.

// An upload's id in any form the API takes: hyphens anywhere or none, in braces, or as a URN.
const ID = /uploads\/(?:urn:uuid:)?\{?([0-9a-f](?:-*[0-9a-f]){31})/i
// Stands for whatever page the post is on.
const PAGE = 'page.invalid'

const bare = (host: string): string => host.replace(/\.+$/, '').toLowerCase()

/** This install's host names as a browser writes them. One that starts with a dot covers those under it. */
export function hostNames(hosts: string[]): string[] {
  return hosts.flatMap((host) => {
    const under = host.startsWith('.') ? '.' : ''
    const name = host.slice(under.length)
    try {
      return [under + bare(new URL(`http://${name.includes(':') && !name.startsWith('[') ? `[${name}]` : name}`).hostname)]
    } catch {
      return []
    }
  })
}

const isOurs = (host: string, ours: string[]): boolean =>
  host === PAGE || ours.some((name) => (name.startsWith('.') ? host === name.slice(1) || host.endsWith(name) : host === name))

/** Percent-encoding undone as often as it was applied. What can't be undone is left. */
function decoded(path: string): string {
  for (let i = 0; i < 4; i++) {
    const plain = path.replace(/%([0-9a-f]{2})/gi, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)))
    if (plain === path) break
    path = plain
  }
  return path
}

/** The upload an address leads to, or null for any other address. */
export function uploadOf(address: string, ours: string[]): string | null {
  // A post is read over http or https, and `https:/host` means a different thing on each.
  for (const scheme of ['https', 'http']) {
    let url: URL
    try {
      url = new URL(address, `${scheme}://${PAGE}/`)
    } catch {
      continue
    }
    if (!/^https?:$/.test(url.protocol) || !isOurs(bare(url.hostname), ours)) continue
    const path = decoded(url.pathname).replace(/[/\\]+/g, '/')
    const api = path.search(/\/api\//i)
    const id = api < 0 ? undefined : ID.exec(path.slice(api))?.[1]
    if (id) return id.replaceAll('-', '').toLowerCase().replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, '$1-$2-$3-$4-$5')
  }
  return null
}
