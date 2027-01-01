// OpenOptimize crawlers: a Cloudflare Worker that says which crawlers asked your site for a page.
// It passes every request on untouched. Only crawlers' requests are noted, and they are sent after
// the page has gone out, so it adds no wait. MIT license.

const ADDRESS = '__ADDRESS__'
const SECRET = '__SECRET__'

const NAMED = /__NAMED__/i
const SAYS_SO = /(?:bot|crawler|spider)(?![a-z])/i
const PHONES = /(?<![a-z0-9])cubot(?![a-z0-9])/gi

// Requests wait here a few seconds so that many go in one batch. Cloudflare stops what is left 30 seconds
// after the page went out, so waiting, sending and trying again all have to fit in that.
const WAIT = 10_000
const TRY_AGAIN = 5_000
const GIVE_UP = 5_000
const MOST = 1_000
// OpenOptimize takes no batch over 10 MB, and what waits here is in memory the site's Workers share.
const MOST_TEXT = 1_000_000
const LINE_MOST = 8_000
const AGENT_MOST = 1_000
let waiting = []
let size = 0
// When the batch being collected was begun, or 0. A time, as Cloudflare can stop a wait part way.
let collecting = 0

export function isCrawler(agent) {
  return NAMED.test(agent) || SAYS_SO.test(agent.replace(PHONES, ''))
}

function noted(request, response, at) {
  const url = new URL(request.url)
  const line = {
    // Cloudflare's own name for the request, so one sent twice is counted once.
    id: request.headers.get('cf-ray') || crypto.randomUUID(),
    time: at.toISOString(), host: url.host, path: url.pathname + url.search, status: response.status,
    user_agent: request.headers.get('user-agent').slice(0, AGENT_MOST), ip: request.headers.get('cf-connecting-ip') || '',
  }
  // Left out when it isn't known, as that isn't the same as nothing. A HEAD request is sent none of it.
  const bytes = request.method !== 'HEAD' && response.headers.get('content-length')
  if (bytes) line.bytes = Number(bytes)
  return JSON.stringify(line)
}

const pause = (ms) => new Promise((done) => setTimeout(done, ms))

async function send(lines) {
  for (const wait of [0, TRY_AGAIN]) {
    if (wait) await pause(wait)
    try {
      const answer = await fetch(ADDRESS, {
        method: 'POST', body: lines.join('\n') + '\n', signal: AbortSignal.timeout(GIVE_UP),
        // The secret goes to this address and nowhere it might lead, such as a sign-in page.
        redirect: 'manual',
        headers: { Authorization: `Bearer ${SECRET}`, 'Content-Type': 'application/x-ndjson' },
      })
      const said = answer.status === 200 ? await answer.json().catch(() => null) : null
      if (typeof said?.kept === 'number') return
      console.warn(answer.status === 200 ? 'Something other than OpenOptimize answered' : `OpenOptimize answered ${answer.status}`)
      // Asking again changes nothing when the secret or the lines are wrong.
      if (answer.status < 500 && answer.status !== 429) return
    } catch (error) {
      console.warn(`OpenOptimize couldn't be reached: ${error}`)
    }
  }
}

async function collect() {
  await pause(WAIT)
  const lines = waiting
  waiting = []
  size = 0
  collecting = 0
  if (lines.length) await send(lines)
}

function note(request, response, at, ctx) {
  const line = noted(request, response, at)
  if (line.length <= LINE_MOST && waiting.length < MOST && size + line.length <= MOST_TEXT) {
    waiting.push(line)
    size += line.length
  }
  if (waiting.length && Date.now() - collecting > 3 * WAIT) {
    collecting = Date.now()
    ctx.waitUntil(collect())
  }
}

export default {
  async fetch(request, env, ctx) {
    // Should anything here fail, Cloudflare asks the site as if this weren't there.
    ctx.passThroughOnException()
    const at = new Date()
    let response
    try {
      response = await fetch(request)
    } catch (error) {
      if (request.method === 'GET' || request.method === 'HEAD') throw error
      // A form can't be sent a second time: what was in it is used up, or the site may have it already.
      return new Response('The site couldn’t be reached. Try again soon.', { status: 502 })
    }
    try {
      if (isCrawler(request.headers.get('user-agent') || '')) note(request, response, at, ctx)
    } catch (error) {
      console.warn(`OpenOptimize couldn't note a request: ${error}`)
    }
    return response
  },
}
