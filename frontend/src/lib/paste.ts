// Tidy HTML pasted from a word processor or a web page before the editor reads
// it. The editor already drops what a draft cannot hold (fonts, colours, sizes,
// spacing); this repairs the structure those apps keep in styling instead of tags.

const WORD_LIST = /mso-list:\s*(\S+)\s+level(\d+)/i
const WORD_MARKER = /mso-list:\s*ignore/i
const NUMBERED = /^(\d+|[a-z]{1,2}|[ivxlcdm]+)[.)]$/i
const styleOf = (el: Element) => el.getAttribute('style') ?? ''

/** Word writes a list as paragraphs with a level in their style and the marker typed in. */
function wordLists(body: HTMLElement): void {
  const doc = body.ownerDocument
  let stack: { list: HTMLElement; level: number }[] = []
  let current = ''
  for (const p of [...body.querySelectorAll('p')].filter((el) => WORD_LIST.test(styleOf(el)))) {
    const [, id, depth] = WORD_LIST.exec(styleOf(p))!
    const level = Number(depth)
    const marker = [...p.querySelectorAll('span')].find((el) => WORD_MARKER.test(styleOf(el)))
    const numbered = NUMBERED.test((marker?.textContent ?? '').replace(/ /g, ' ').trim())
    marker?.remove()

    // A different list id is a new list, even when it follows straight on.
    if (id !== current || !stack.length || p.previousElementSibling !== stack[0]!.list) stack = []
    current = id!
    while (stack.length && stack.at(-1)!.level > level) stack.pop()
    let top = stack.at(-1)
    if (!top || top.level < level) {
      const list = doc.createElement(numbered ? 'ol' : 'ul')
      if (top?.list.lastElementChild) top.list.lastElementChild.append(list)
      else if (top) top.list.append(list)
      else p.before(list)
      top = { list, level }
      stack.push(top)
    }
    const item = doc.createElement('li')
    const text = doc.createElement('p')
    text.append(...p.childNodes)
    item.append(text)
    top.list.append(item)
    p.remove()
  }
}

const isBlank = (el: Element) => !el.querySelector('img') && (el.textContent ?? '').replace(/[\s ]/g, '') === ''

export function cleanPaste(html: string): string {
  const body = new DOMParser().parseFromString(html, 'text/html').body

  for (const el of [...body.querySelectorAll('style, script, meta, link, title, xml')]) el.remove()
  // Word's own tags (<o:p>) hold only spacing.
  for (const el of [...body.querySelectorAll('*')]) if (el.tagName.includes(':')) el.remove()

  // Google Docs wraps the whole selection in one <b> that is not bold.
  for (const el of [...body.querySelectorAll('b[id^="docs-internal-guid"]')]) el.replaceWith(...el.childNodes)

  wordLists(body)

  // Links arrive underlined by styling; in a draft a link is underlined because it is a link.
  for (const el of [...body.querySelectorAll<HTMLElement>('a, a *')]) {
    el.style.removeProperty('text-decoration')
    el.style.removeProperty('text-decoration-line')
  }

  // A draft has three heading levels; anything deeper is kept as the third.
  for (const el of [...body.querySelectorAll('h4, h5, h6')]) {
    const h3 = body.ownerDocument.createElement('h3')
    h3.append(...el.childNodes)
    el.replaceWith(h3)
  }

  // A link keeps its address and a picture its address and description; tracking, sizes and classes stay behind.
  const keep = (el: Element, names: string[]) => {
    for (const name of el.getAttributeNames()) if (!names.includes(name)) el.removeAttribute(name)
  }
  for (const el of [...body.querySelectorAll('a')]) keep(el, ['href', 'style'])
  for (const el of [...body.querySelectorAll('img')]) {
    // A picture on the writer's own disk cannot be shown to anyone else.
    if (!/^https?:/i.test(el.getAttribute('src') ?? '')) el.remove()
    else keep(el, ['src', 'alt', 'title'])
  }
  // A picture alone in a paragraph stands on its own, without an empty line left behind.
  for (const el of [...body.querySelectorAll('p')]) {
    const pictures = [...el.querySelectorAll('img')]
    if (pictures.length && (el.textContent ?? '').replace(/[\s\u00a0]/g, '') === '') el.replaceWith(...pictures)
  }

  // Blank lines used for spacing.
  for (const el of [...body.querySelectorAll('p')]) if (isBlank(el) && !el.closest('td, th')) el.remove()
  for (const el of [...body.children]) if (el.tagName === 'BR') el.remove()

  return body.innerHTML
}
