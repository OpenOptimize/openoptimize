/**
 * Put rich text on the clipboard with a plain-text twin, so a paste into a word
 * processor or a CMS keeps headings, lists, links and tables.
 */
export async function copyRich(html: string, text: string): Promise<boolean> {
  try {
    await navigator.clipboard.write([
      new ClipboardItem({
        'text/html': new Blob([html], { type: 'text/html' }),
        'text/plain': new Blob([text], { type: 'text/plain' }),
      }),
    ])
    return true
  } catch {
    return copyByEvent({ 'text/html': html, 'text/plain': text })
  }
}

/** Put text on the clipboard as it is, with no rich twin: Markdown must paste as Markdown. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return copyByEvent({ 'text/plain': text })
  }
}

// The clipboard API needs HTTPS or localhost. A self-hosted install on plain HTTP still gets a copy this way.
function copyByEvent(kinds: Record<string, string>): boolean {
  let done = false
  const fill = (e: ClipboardEvent) => {
    for (const [kind, data] of Object.entries(kinds)) e.clipboardData?.setData(kind, data)
    e.preventDefault()
    done = true
  }
  document.addEventListener('copy', fill)
  try {
    document.execCommand('copy')
  } finally {
    document.removeEventListener('copy', fill)
  }
  return done
}
