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
    // The clipboard API needs HTTPS or localhost. A self-hosted install on plain HTTP still gets a copy this way.
    let done = false
    const fill = (e: ClipboardEvent) => {
      e.clipboardData?.setData('text/html', html)
      e.clipboardData?.setData('text/plain', text)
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
}
