// @vitest-environment jsdom
import { Editor } from '@tiptap/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { draftExtensions } from '../src/lib/draft-schema'
import { toMarkdown } from '../src/lib/export'
import { linkAddresses, memberAddresses, outsideImages } from '../src/lib/image-address'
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
  const link = linkAddresses('https://oo.example', 'tok')

  it('carries its address outside the app, its description and its caption', () => {
    const doc = image({ src: '/api/uploads/1f0e', alt: 'A jar', caption: 'Day *three*' })
    expect(toMarkdown(doc, member.outside)).toBe('![A jar](https://oo.example/api/uploads/1f0e/k3y)\n*Day \\*three\\**\n')
    expect(toMarkdown(doc, link.outside)).toBe('![A jar](https://oo.example/api/shared/tok/uploads/1f0e)\n*Day \\*three\\**\n')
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
    const link = linkAddresses('https://oo.example', 'tok')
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
