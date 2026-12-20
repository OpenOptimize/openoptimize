// @vitest-environment jsdom
import { Editor } from '@tiptap/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { toMarkdown } from '../src/lib/export'
import { imageAt, keptAddress, keptAddresses, linkAddresses, memberAddresses, outsideImages, uploadIdOf, type ImageAddresses } from '../src/lib/image-address'
import { limitText, uploadImages, type Uploads } from '../src/lib/image'

// Closed after each test: an editor left open can run a timer after the test environment has gone.
const open: Editor[] = []
afterEach(() => {
  for (const editor of open.splice(0)) editor.destroy()
})
const draft = (content: string | object, uploads?: Uploads) => {
  const editor = new Editor({ extensions: draftExtensions({ uploads: () => uploads ?? null }), content })
  open.push(editor)
  return editor
}
const images = (editor: Editor) => (editor.getJSON().content ?? []).filter((n) => n.type === 'image').map((n) => n.attrs)
const image = (attrs: object) => ({ type: 'doc', content: [{ type: 'image', attrs }] })

describe('an image in the draft', () => {
  it('reads a pasted figure as one image with its caption, and a bare picture without one', () => {
    const editor = draft('<figure data-width="50" data-align="center"><img src="https://a.example/jar.png" alt="A jar"><figcaption> Day  three </figcaption></figure><p>Text</p><img src="https://a.example/b.png">')
    expect(images(editor)).toEqual([
      { src: 'https://a.example/jar.png', alt: 'A jar', title: null, caption: 'Day three', width: 50, align: 'center' },
      { src: 'https://a.example/b.png', alt: null, title: null, caption: null, width: null, align: null },
    ])
  })

  it('leaves a figure that holds something else to the other rules, and drops a picture typed into the page itself', () => {
    const editor = draft('<figure><table><tr><td>Cost</td></tr></table><figcaption>Prices</figcaption></figure><img src="data:image/png;base64,AAAA" alt="inline">')
    expect(images(editor)).toEqual([])
    expect(editor.getText()).toContain('Cost')
  })

  it('ignores a size or place it does not know', () => {
    const editor = draft('<img src="https://a.example/a.png" data-width="400" data-align="justify" width="800">')
    expect(images(editor)).toEqual([{ src: 'https://a.example/a.png', alt: null, title: null, caption: null, width: null, align: null }])
  })

  it('writes a plain picture as an img, with its size and place as styles a paste keeps', () => {
    expect(draft(image({ src: 'https://a.example/a.png', alt: 'A jar' })).getHTML()).toBe('<img src="https://a.example/a.png" alt="A jar">')
    expect(draft(image({ src: 'https://a.example/a.png', alt: 'A jar', width: 50, align: 'right' })).getHTML()).toBe(
      '<img src="https://a.example/a.png" alt="A jar" data-width="50" data-align="right" style="width: 50%; display: block; margin-left: auto;">',
    )
  })

  it('writes a captioned picture as a figure, and reads its own output back unchanged', () => {
    const attrs = { src: '/api/uploads/1f0e', alt: 'A jar', title: null, caption: 'Day three', width: 75, align: 'center' }
    const html = draft(image(attrs)).getHTML()
    expect(html).toBe('<figure data-width="75" data-align="center" style="width: 75%; margin-left: auto; margin-right: auto;"><img src="/api/uploads/1f0e" alt="A jar" style="width: 100%;"><figcaption>Day three</figcaption></figure>')
    expect(images(draft(html))).toEqual([attrs])
  })
})

describe('uploading', () => {
  const file = (name: string, type: string, size = 10) => new File([new Uint8Array(size)], name, { type })
  const settled = () => new Promise((r) => setTimeout(r, 0))

  it('puts the image below the block the cursor is in once it has arrived, and never before', async () => {
    let arrive: (src: string) => void = () => {}
    const uploads: Uploads = { send: () => new Promise((r) => { arrive = r }), maxBytes: 1000, onError: vi.fn() }
    const editor = draft('<h1>Title</h1><p>Text</p>', uploads)
    editor.commands.setTextSelection(3)
    uploadImages(editor, [file('jar.png', 'image/png')])
    expect(images(editor)).toEqual([])
    // Typing above while it uploads moves the place with the text.
    editor.commands.insertContentAt(1, 'A ')
    arrive('/api/uploads/1f0e')
    await settled()
    expect((editor.getJSON().content ?? []).map((n) => n.type)).toEqual(['heading', 'image', 'paragraph'])
    expect(images(editor)[0]).toMatchObject({ src: '/api/uploads/1f0e', alt: null })
    expect(uploads.onError).not.toHaveBeenCalled()
  })

  it('refuses a file of the wrong kind or size before sending it, and says what is allowed', () => {
    const uploads: Uploads = { send: vi.fn(), maxBytes: 1000, onError: vi.fn() }
    const editor = draft('<p>Text</p>', uploads)
    uploadImages(editor, [file('logo.svg', 'image/svg+xml'), file('huge.png', 'image/png', 2000)])
    expect(uploads.send).not.toHaveBeenCalled()
    expect(vi.mocked(uploads.onError).mock.calls.map(([m]) => m)).toEqual([
      '"logo.svg" is not an image this draft can hold. Use PNG, JPEG, GIF or WebP, up to 0 MB each.',
      '"huge.png" is too big. Use PNG, JPEG, GIF or WebP, up to 0 MB each.',
    ])
    expect(limitText(10_000_000)).toBe('PNG, JPEG, GIF or WebP, up to 10 MB each.')
  })

  it('says why when the server refuses, and leaves the draft as it was', async () => {
    const uploads: Uploads = { send: () => Promise.reject(new Error('That image is too big.')), maxBytes: 1000, onError: vi.fn() }
    const editor = draft('<p>Text</p>', uploads)
    const before = editor.getJSON()
    uploadImages(editor, [file('jar.png', 'image/png')])
    await settled()
    expect(uploads.onError).toHaveBeenCalledWith('That image is too big.')
    expect(editor.getJSON()).toEqual(before)
  })

  it('does nothing where nothing can be uploaded', () => {
    const editor = draft('<p>Text</p>')
    uploadImages(editor, [file('jar.png', 'image/png')])
    expect(images(editor)).toEqual([])
  })
})

describe('an uploaded image in an export', () => {
  const member = memberAddresses('https://oo.example/', () => ({ '1f0e': '/api/uploads/1f0e/k3y' }))
  const link = linkAddresses('https://oo.example', 'tok', () => ({ '1f0e': '/api/uploads/1f0e/l1nk/k3y' }))

  it('carries its address outside the app, its description and its caption', () => {
    const doc = image({ src: '/api/uploads/1f0e', alt: 'A jar', caption: 'Day *three*' })
    expect(toMarkdown(doc, member.outside)).toBe('![A jar](https://oo.example/api/uploads/1f0e/k3y)\n*Day \\*three\\**\n')
    // A writer's copy carries the address made for their link, never the link's token.
    expect(toMarkdown(doc, link.outside)).toBe('![A jar](https://oo.example/api/uploads/1f0e/l1nk/k3y)\n*Day \\*three\\**\n')
    expect(toMarkdown(doc, link.outside)).not.toContain('tok')
    expect(toMarkdown(doc)).toBe('![A jar](/api/uploads/1f0e)\n*Day \\*three\\**\n')
  })

  it('changes only uploads in copied HTML, and leaves other images where they are', () => {
    const html = '<figure><img src="/api/uploads/1f0e" alt="A jar"></figure><img src="https://a.example/api/uploads/x"><img alt="b" src="/api/uploads/1f0e">'
    expect(outsideImages(html, member.outside)).toBe('<figure><img src="https://oo.example/api/uploads/1f0e/k3y" alt="A jar"></figure><img src="https://a.example/api/uploads/x"><img alt="b" src="https://oo.example/api/uploads/1f0e/k3y">')
    expect(member.outside('https://a.example/a.png')).toBe('https://a.example/a.png')
  })

  it('keeps the in-app address for an upload the brief does not know, and adds one sent since', () => {
    const known: Record<string, string> = {}
    const addresses = memberAddresses('https://oo.example', () => known)
    expect(addresses.outside('/api/uploads/9a9a')).toBe('https://oo.example/api/uploads/9a9a')
    known['9a9a'] = '/api/uploads/9a9a/new'
    expect(addresses.outside('/api/uploads/9a9a')).toBe('https://oo.example/api/uploads/9a9a/new')
  })
})

describe('where the page loads an uploaded image from', () => {
  it('is the stored path for a member, and through the link on a share link', () => {
    const link = linkAddresses('https://oo.example', 'tok', () => ({}))
    const doc = image({ src: '/api/uploads/1f0e', alt: 'A jar' })
    const shown = (addresses: ReturnType<typeof linkAddresses>) => {
      const editor = new Editor({ extensions: draftExtensions({ addresses: () => addresses }), content: doc })
      open.push(editor)
      return editor
    }
    const onLink = shown(link)
    const onMember = shown(memberAddresses('https://oo.example', () => ({})))
    const option = (editor: Editor) => (editor.extensionManager.extensions.find((e) => e.name === 'image')!.options as { shown: () => (src: string) => string }).shown()
    expect(option(onLink)('/api/uploads/1f0e')).toBe('/api/shared/tok/uploads/1f0e')
    expect(option(onMember)('/api/uploads/1f0e')).toBe('/api/uploads/1f0e')
    expect(option(onLink)('https://a.example/a.png')).toBe('https://a.example/a.png')
    // What is saved is the same either way: the draft keeps the path, not the link.
    expect(onLink.getJSON()).toEqual(onMember.getJSON())
    expect(onLink.getHTML()).toContain('src="/api/uploads/1f0e"')
  })
})

describe('a writer\'s copy', () => {
  it('keeps the in-app address for an upload the link does not know, so no token leaves', () => {
    const known: Record<string, string> = {}
    const link = linkAddresses('https://oo.example', 'tok', () => known)
    expect(link.outside('/api/uploads/9a9a')).toBe('/api/uploads/9a9a')
    known['9a9a'] = '/api/uploads/9a9a/l1nk/new'
    expect(link.outside('/api/uploads/9a9a')).toBe('https://oo.example/api/uploads/9a9a/l1nk/new')
    expect(link.shown('/api/uploads/9a9a')).toBe('/api/shared/tok/uploads/9a9a')
  })
})

const ID = '1f0e2d3c-4b5a-4968-8776-655443322110'
const LINK = '0b0c7f4e-2b8e-4d5c-9b1a-6d7e8f901234'

describe('an image pasted in', () => {
  it('goes back to the upload\'s own address when it came from this install', () => {
    const here = 'https://oo.example'
    for (const carried of [
      `/api/uploads/${ID}/k3y`,
      `${here}/api/uploads/${ID}/k3y`,
      `${here}/api/uploads/${ID}/${LINK}/k3y`,
      `${here}/api/shared/tok/uploads/${ID}`,
      `/api/shared/tok/uploads/${ID}?x=1`,
      `${here}/api/uploads/${ID.toUpperCase()}`,
    ]) expect(keptAddress(carried, here)).toBe(`/api/uploads/${ID}`)
    // From anywhere else, or not an upload, it is kept as it is.
    expect(keptAddress(`https://other.example/api/uploads/${ID}/k3y`, here)).toBe(`https://other.example/api/uploads/${ID}/k3y`)
    expect(keptAddress('https://a.example/a.png', here)).toBe('https://a.example/a.png')
    expect(keptAddress('/api/uploads/not-an-id/k3y', here)).toBe('/api/uploads/not-an-id/k3y')
    expect(keptAddress('not a url:', here)).toBe('not a url:')
  })

  it('saves no key or link in the draft when a copy from this install is pasted', () => {
    const editor = draft('<p>Start</p>')
    const here = window.location.origin
    editor.view.pasteHTML(
      `<p>Copied</p><img src="${here}/api/uploads/${ID}/k3y" alt="A jar"><img src="${here}/api/shared/tok/uploads/${ID}"><img src="${here}/api/uploads/${ID}/${LINK}/k3y"><img src="https://a.example/a.png">`,
      new Event('paste') as ClipboardEvent,
    )
    const srcs = images(editor).map((a) => a?.src)
    expect(srcs).toEqual([`/api/uploads/${ID}`, `/api/uploads/${ID}`, `/api/uploads/${ID}`, 'https://a.example/a.png'])
    expect(JSON.stringify(editor.getJSON())).not.toMatch(/k3y|tok|0b0c7f4e/)
  })
})

describe('a copy made with the keyboard', () => {
  const copied = (editor: Editor) => {
    editor.commands.selectAll()
    const put: Record<string, string> = {}
    const event = new Event('copy', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'clipboardData', { value: { clearData: () => {}, setData: (type: string, value: string) => { put[type] = value }, getData: () => '' } })
    editor.view.dom.dispatchEvent(event)
    return put['text/html'] ?? ''
  }
  const editorWith = (addresses: () => ImageAddresses) => {
    const editor = new Editor({ extensions: draftExtensions({ addresses }), content: image({ src: `/api/uploads/${ID}`, alt: 'A jar' }) })
    open.push(editor)
    return editor
  }

  it('carries what Copy draft carries, for a member and for a writer, and leaves the draft as it was', () => {
    const member = editorWith(() => memberAddresses('https://oo.example', () => ({ [ID]: `/api/uploads/${ID}/k3y` })))
    const writer = editorWith(() => linkAddresses('https://oo.example', 'tok', () => ({ [ID]: `/api/uploads/${ID}/${LINK}/l1k` })))
    expect(copied(member)).toContain(`src="https://oo.example/api/uploads/${ID}/k3y"`)
    const fromWriter = copied(writer)
    expect(fromWriter).toContain(`src="https://oo.example/api/uploads/${ID}/${LINK}/l1k"`)
    expect(fromWriter).not.toContain('tok')
    expect(member.getHTML()).toContain(`src="/api/uploads/${ID}"`)
    expect(writer.getHTML()).toContain(`src="/api/uploads/${ID}"`)
  })
})

describe('second review', () => {
  const here = () => window.location.origin
  const COMPACT = ID.replace(/-/g, '')

  it('Add image saves an address from this install as the upload\'s own, keeping no token or key', () => {
    for (const typed of [
      `${here()}/api/shared/tok/uploads/${ID}`,
      `${here()}/api/uploads/${ID}/k3y`,
      ` ${here()}/api/uploads/${ID}/${LINK}/l1k `,
    ]) expect(imageAt(typed, ' A jar ')).toEqual({ type: 'image', attrs: { src: `/api/uploads/${ID}`, alt: 'A jar' } })
    expect(imageAt('https://a.example/a.png', '').attrs.src).toBe('https://a.example/a.png')
  })

  it('reads an id without hyphens as the same upload', () => {
    expect(keptAddress(`${here()}/api/uploads/${COMPACT}/k3y`)).toBe(`/api/uploads/${ID}`)
    expect(keptAddress(`/api/uploads/${COMPACT.toUpperCase()}/${LINK}/l1k`)).toBe(`/api/uploads/${ID}`)
    expect(keptAddress(`/api/shared/tok/uploads/${COMPACT}`)).toBe(`/api/uploads/${ID}`)
    const editor = draft('<p>Start</p>')
    editor.view.pasteHTML(`<img src="${here()}/api/uploads/${COMPACT}/k3y">`, new Event('paste') as ClipboardEvent)
    expect(images(editor).map((a) => a?.src)).toEqual([`/api/uploads/${ID}`])
  })

  it('treats a full address from this install, saved before the upgrade, as the upload', () => {
    const legacy = `${here()}/api/uploads/${ID}`
    expect(uploadIdOf(legacy)).toBe(ID)
    const writer = linkAddresses('https://oo.example', 'tok', () => ({ [ID]: `/api/uploads/${ID}/${LINK}/l1k` }))
    const member = memberAddresses('https://oo.example', () => ({ [ID]: `/api/uploads/${ID}/k3y` }))
    // Shown through the link for a writer, and carried at the address that works outside.
    expect(writer.shown(legacy)).toBe(`/api/shared/tok/uploads/${ID}`)
    expect(writer.outside(legacy)).toBe(`https://oo.example/api/uploads/${ID}/${LINK}/l1k`)
    expect(member.shown(legacy)).toBe(`/api/uploads/${ID}`)
    expect(outsideImages(`<img src="${legacy}" alt="a"><img src="https://a.example/a.png?x=1&amp;y=2">`, member.outside)).toBe(
      `<img src="https://oo.example/api/uploads/${ID}/k3y" alt="a"><img src="https://a.example/a.png?x=1&amp;y=2">`,
    )
    expect(toMarkdown(image({ src: legacy, alt: 'A jar' }), writer.outside)).toBe(`![A jar](https://oo.example/api/uploads/${ID}/${LINK}/l1k)\n`)
    // An upload the writer's link does not list keeps the in-app address, never a token.
    expect(writer.outside(`${here()}/api/uploads/${LINK}`)).toBe(`${here()}/api/uploads/${LINK}`)
  })
})

describe('every spelling of an address from this install', () => {
  const here = () => window.location.origin
  const host = () => new URL(here()).host
  const hyphensEncoded = ID.replace(/-/g, '%2D')
  const spellings = () => [
    `/api/shared/tok/uploads/urn:uuid:${ID}`,
    `/api/uploads/{${ID}}/k3y`,
    `/api/uploads/URN:UUID:{${ID.toUpperCase()}}/${LINK}/l1k`,
    `/api/uploads/${hyphensEncoded}/k3y`,
    `/api/uploads/${ID.replace(/-/g, '%252D')}/k3y`,
    `//${host()}/api/shared/tok/uploads/${ID}`,
    // The port written out, and the host name in capitals with its trailing dot.
    `${new URL(here()).protocol}//${new URL(here()).hostname.toUpperCase()}.:${new URL(here()).port || 80}/api/shared/tok/uploads/${ID}`,
    `${here()}\\api\\shared\\tok\\uploads\\${ID}`,
    `/api/sha\tred/tok/up\nloads/${ID}`,
    `/api/shared/tok/./uploads/${ID}`,
    `/api/uploads/x/../${ID}/k3y`,
  ]

  it('is kept as the upload’s own address, with no token or key, in JSON, HTML and Markdown', () => {
    for (const src of spellings()) {
      expect(keptAddress(src), src).toBe(`/api/uploads/${ID}`)
      expect(imageAt(src, '').attrs.src, src).toBe(`/api/uploads/${ID}`)
      const editor = draft('<p>Start</p>')
      editor.view.pasteHTML(`<img src="${src.replace(/"/g, '&quot;')}" alt="A jar">`, new Event('paste') as ClipboardEvent)
      expect(JSON.stringify(editor.getJSON()), src).not.toMatch(/tok|k3y|l1k/)
      expect(editor.getHTML(), src).not.toMatch(/tok|k3y|l1k/)
      expect(toMarkdown(editor.getJSON(), keptAddresses.outside), src).not.toMatch(/tok|k3y|l1k/)
    }
  })

  it('leaves an image on another host, or another scheme, as it is', () => {
    for (const src of [`https://a.example/api/uploads/${ID}/k3y`, `https://${new URL(here()).hostname}.evil.example/api/uploads/${ID}/k3y`, `ftp://${host()}/api/uploads/${ID}/k3y`, 'data:image/png;base64,AAAA']) {
      expect(keptAddress(src)).toBe(src)
    }
  })
})

describe('which uploads are the brief’s own', () => {
  const ID = '1f0e0000-0000-4000-8000-000000000000'
  it('is known to a member from the list, and to a guest from the images the draft shows', () => {
    const member = memberAddresses('https://oo.example', () => ({ [ID]: '/k' }))
    expect(member.owns?.(ID)).toBe(true)
    expect(member.owns?.('2f0e0000-0000-4000-8000-000000000000')).toBe(false)
    // A guest's list holds none, so the images the draft shows, which the server says are the brief's own, stand in.
    const guest = memberAddresses('https://oo.example', () => ({}), false, [ID.toUpperCase()])
    expect(guest.owns?.(ID)).toBe(true)
    expect(guest.owns?.('2f0e0000-0000-4000-8000-000000000000')).toBe(false)
  })
})
