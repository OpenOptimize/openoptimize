// What a site installs to send its crawlers' requests here, each with its own address and secret in it.
import { useState, type ReactNode } from 'react'
import { Check, Copy, Download } from 'lucide-react'
import { Notice } from '@/components/Head'
import { GUIDE } from '@/components/Shell'
import { copyText } from '@/lib/clipboard'
import type { CrawlerLog, CrawlersConnected, Site } from '@/lib/types'
import { ConnectCloudflare } from './ConnectCloudflare'

const WAYS = { worker: 'Cloudflare', wordpress: 'WordPress', script: 'Nginx or Apache', other: 'Anything else' } as const
type Way = keyof typeof WAYS

function Copied({ label, value }: { label: string; value: string }) {
  const [done, setDone] = useState(false)
  return (
    <div>
      <span className="mb-1 block text-[12.5px] text-muted-foreground">{label}</span>
      <span className="flex items-center gap-2">
        <input readOnly aria-label={label} value={value} onFocus={(e) => e.currentTarget.select()} className="h-9 min-w-0 flex-1 rounded-lg border bg-background px-3 font-mono text-[12.5px] outline-none focus:ring-2 focus:ring-ring max-sm:h-10" />
        <button type="button" className="btn max-sm:h-10" aria-label={`Copy ${label.toLowerCase()}`} onClick={() => void copyText(value).then((ok) => { setDone(ok); if (ok) window.setTimeout(() => setDone(false), 1800) })}>
          {done ? <><Check aria-hidden className="size-4 text-good" />Copied</> : <><Copy aria-hidden className="size-4" />Copy</>}
        </button>
      </span>
    </div>
  )
}

const Steps = ({ children }: { children: ReactNode }) => <ol className="list-decimal space-y-1.5 pl-5 marker:text-muted-foreground">{children}</ol>

export function CrawlerSenders({ site, log, connected }: { site: Site; log: CrawlerLog; connected: (said: CrawlersConnected) => void }) {
  const [way, setWay] = useState<Way>('worker')
  const get = (what: string, label: string) => <a className="btn max-sm:h-10" href={`/api/sites/${site.id}/crawler-log/senders/${what}`} download><Download aria-hidden className="size-4" />{label}</a>
  return (
    <div className="space-y-3">
      <div className="max-w-full overflow-x-auto">
        <span role="group" aria-label="What sends it" className="seg">{(Object.keys(WAYS) as Way[]).map((w) => <button key={w} type="button" aria-pressed={way === w} className="max-sm:h-9!" onClick={() => setWay(w)}>{WAYS[w]}</button>)}</span>
      </div>
      {!log.public && way !== 'worker' && <Notice>{log.address} can’t be reached from outside your network, or isn’t https. Check your server can reach it.</Notice>}
      {way === 'worker' && (
        <>
          <p className="text-muted-foreground">For a site behind Cloudflare. It sees pages given from a cache too, but not requests Cloudflare’s own security rules turn away. Only crawlers’ requests are sent, after the page has gone out.</p>
          <ConnectCloudflare site={site} log={log} done={connected} />
          <details>
            <summary className="cursor-pointer font-medium max-sm:py-2">Or add it by hand</summary>
            <div className="mt-2.5 space-y-3">
              {get('worker', 'Download the Worker')}
              <Steps>
                <li>In Cloudflare, make a new Worker and paste the file in as its code.</li>
                <li>Under the Worker’s domains and routes, add a route for this site, such as <code>{new URL(site.home).host}/*</code>.</li>
                <li>Set the route to fail open, so the site carries on if your plan’s daily limit is passed.</li>
              </Steps>
            </div>
          </details>
        </>
      )}
      {way === 'wordpress' && (
        <>
          <p className="text-muted-foreground">For a WordPress site with no page cache. A page that a cache gives out never reaches WordPress, so it isn’t counted.</p>
          {get('wordpress', 'Download the plugin')}
          <Steps>
            <li>In WordPress, open Plugins, press Add New Plugin, then Upload Plugin.</li>
            <li>Choose the file, install it and activate it.</li>
            <li>Behind Cloudflare or another proxy, <a className="font-medium text-foreground underline underline-offset-2" href={`${GUIDE}crawlers/#wordpress`} target="_blank" rel="noreferrer">say where the visitor’s IP address is</a>, or real crawlers will look fake.</li>
          </Steps>
        </>
      )}
      {way === 'script' && (
        <>
          <p className="text-muted-foreground">For a server you can sign in to. It follows the access log and sends only the lines crawlers made. It needs Python 3.8 or later.</p>
          {get('script', 'Download the script')}
          <Steps>
            <li>Copy the file to your server, where only its owner can read it.</li>
            <li>Run it with the path of your access log: <code className="wrap-anywhere">python3 send-crawlers.py /var/log/nginx/access.log</code></li>
            <li>Keep it running as a service. <a className="font-medium text-foreground underline underline-offset-2" href={`${GUIDE}crawlers/#keep-the-script-running`} target="_blank" rel="noreferrer">How to</a></li>
          </Steps>
        </>
      )}
      {way === 'other' && (
        <>
          <p className="text-muted-foreground">Send batches of requests with POST, one on each line, as JSON or as your server logs them. Put the secret in an Authorization header, after “Bearer”.</p>
          <Copied label="Address" value={log.address} />
          <Copied label="Secret" value={log.secret} />
        </>
      )}
      {way !== 'other' && <p className="text-[12.5px] text-muted-foreground">The file has this site’s secret in it, so keep it to yourself. Use only one method, or requests are counted twice.</p>}
    </div>
  )
}
