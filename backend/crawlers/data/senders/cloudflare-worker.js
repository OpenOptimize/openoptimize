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
let waiting = []
let collecting = false

export function isCrawler(agent) {
  return NAMED.test(agent) || SAYS_SO.test(agent.replace(PHONES, ''))
}

function noted(request, response, at) {
  const url = new URL(request.url)
  const line = {
    // Cloudflare's own name for the request, so one sent twice is counted once.
    id: request.headers.get('cf-ray') || crypto.randomUUID(),
    time: at.toISOString(), host: url.host, path: url.pathname + url.search, status: response.status,
    user_agent: request.headers.get('user-agent'), ip: request.headers.get('cf-connecting-ip') || '',
  }
  // Left out when it isn't known, as that isn't the same as nothing.
  const bytes = response.headers.get('content-length')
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
        headers: { Authorization: `Bearer ${SECRET}`, 'Content-Type': 'application/x-ndjson' },
      })
      if (answer.ok) return
      console.warn(`OpenOptimize answered ${answer.status}`)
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
  collecting = false
  await send(lines)
}

export default {
  async fetch(request, env, ctx) {
    // Should anything here ever fail, the site is asked as if this weren't there.
    ctx.passThroughOnException()
    const at = new Date()
    const response = await fetch(request)
    try {
      if (isCrawler(request.headers.get('user-agent') || '')) {
        if (waiting.length < MOST) waiting.push(noted(request, response, at))
        if (!collecting) {
          collecting = true
          ctx.waitUntil(collect())
        }
      }
    } catch (error) {
      console.warn(`OpenOptimize couldn't note a request: ${error}`)
    }
    return response
  },
}
