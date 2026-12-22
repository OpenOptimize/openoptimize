// Everything a draft's words and addresses pass through on the way into markup.

/**
 * The exports' rule (frontend/src/lib/export.ts), which a frontend test holds this to:
 * an address that would run as code is never written. No scheme means a relative address.
 */
export function safeLink(href: string): boolean {
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(href.replace(/[\u0000-\u0020]/g, ''))
  return !scheme || ['http', 'https', 'mailto', 'tel'].includes(scheme[1]!.toLowerCase())
}

// Control characters are not allowed in HTML, and a browser drops some of them, which
// could join up something that was escaped apart.
const CONTROL = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g
const ENTITIES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '[': '&#91;' }

/** Words as they go between tags. `[` is escaped because WordPress runs `[name]` as a shortcode, wherever it is. */
export const escapeText = (text: string): string => text.replace(CONTROL, '').replace(/[&<>[]/g, (c) => ENTITIES[c]!)

/** A value as it goes between double quotes. */
export const escapeAttribute = (text: string): string =>
  text.replace(CONTROL, '').replace(/[\t\r\n]+/g, ' ').replace(/[&<>"[]/g, (c) => ENTITIES[c]!)

/** A title as WordPress stores one: it is read as HTML, but shortcodes are not run in it. */
export const escapeTitle = (text: string): string => text.replace(/[&<>]/g, (c) => ENTITIES[c]!)

/** An address with nothing in it that is dropped later. Check this, not the original: `java\\x7fscript:` is safe until the \\x7f goes. */
export const cleanAddress = (address: string): string => address.replace(CONTROL, '').replace(/[\t\r\n]/g, '').trim()

/** Plain words on one line. */
export const oneLine = (text: string): string => text.replace(CONTROL, '').replace(/\s+/g, ' ').trim()

/**
 * WordPress swaps an address alone in a paragraph, or alone on a line, for an embed of
 * whatever is there. With its slashes escaped it stays the words it is in the draft. Any
 * address that starts a line is escaped, whatever follows: WordPress and JavaScript don't
 * agree on which characters end one.
 */
export const noEmbeds = (html: string): string => html.replace(/(^|\n)([ \t]*https?:)\/\//gi, '$1$2&#47;&#47;')
