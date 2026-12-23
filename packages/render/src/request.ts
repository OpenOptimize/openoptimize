import { hostNames } from './address.ts'
import { RenderError } from './error.ts'
import { render, type Media } from './wordpress.ts'

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

function mediaOf(value: unknown): Map<string, Media> {
  if (!isObject(value)) throw new RenderError('bad_request', 'The request needs a media map')
  const media = new Map<string, Media>()
  for (const [id, entry] of Object.entries(value)) {
    if (
      !isObject(entry) ||
      typeof entry.id !== 'number' || !Number.isSafeInteger(entry.id) || entry.id < 1 ||
      typeof entry.url !== 'string' || !/^https?:\/\/[^\s]+$/i.test(entry.url)
    ) {
      throw new RenderError('bad_request', `The media map entry for ${id} needs a WordPress id and an http or https address`)
    }
    media.set(id.toLowerCase(), { id: entry.id, url: entry.url })
  }
  return media
}

function answer(request: unknown): unknown {
  if (!isObject(request)) throw new RenderError('bad_request', 'The request is not an object')
  const { op, doc } = request
  if (op !== 'images' && op !== 'wordpress') throw new RenderError('bad_request', 'The request needs an op: images or wordpress')
  if (!isObject(doc) || doc.type !== 'doc') throw new RenderError('bad_request', 'That is not a document')
  const hosts: unknown = request.hosts ?? []
  if (!Array.isArray(hosts) || !hosts.every((h) => typeof h === 'string')) throw new RenderError('bad_request', 'The hosts are not a list of names')
  const ours = hostNames(hosts)
  if (op === 'wordpress') return render(doc, mediaOf(request.media), ours)
  const { title, uploads, outside_images } = render(doc, null, ours)
  return { title, uploads, outside_images }
}

/** One request, as the README sets out. A draft that can't be rendered is an answer, not a crash. */
export function handle(request: unknown): unknown {
  try {
    return answer(request)
  } catch (e) {
    if (!(e instanceof RenderError)) throw e
    return { error: { code: e.code, message: e.message, ...(e.uploads ? { uploads: e.uploads } : {}) } }
  }
}
