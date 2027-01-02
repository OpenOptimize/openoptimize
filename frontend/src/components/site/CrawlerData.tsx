// How crawlers' requests get here: a log file added by hand, or an address the server sends them to.
import { useRef, useState } from 'react'
import { Upload } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import { momentName } from '@/lib/crawlers'
import { count, plural } from '@/lib/sites'
import type { CrawlerLog, CrawlersConnected, LogCounts, LogFile, Site } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { primary } from './bits'
import { ConnectCloudflare } from './ConnectCloudflare'
import { CrawlerSenders } from './CrawlerSenders'

const failed = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
const busy = (log: CrawlerLog | null) => !!log?.uploads.some((u) => u.status === 'reading' || u.status === 'counting')

/** What was left out of a file or a batch, and why. Only what there was any of. */
function leftOut(c: LogCounts): string {
  return ([
    [c.people, 'from people'], [c.outside, 'for addresses outside this site'], [c.inner, 'logged twice by the network in front'],
    [c.dates, 'with a date that can’t be right'], [c.unreadable, 'that couldn’t be read'],
  ] as [number, string][]).filter(([n]) => n > 0).map(([n, why]) => `${count(n)} ${why}`).join(', ')
}

function File({ file }: { file: LogFile }) {
  const { counts, found } = file
  const out = leftOut(counts)
  return (
    <li className="py-2.5">
      <div className="flex items-baseline gap-3">
        <span className="min-w-0 flex-1 truncate font-medium" title={file.name}>{file.name || 'Log file'}</span>
        <span className={`flex-none text-[12.5px] ${file.status === 'failed' ? 'text-over' : 'text-muted-foreground'}`}>{{ reading: 'Reading…', counting: 'Counting…', done: momentName(file.started), failed: 'Stopped' }[file.status]}</span>
      </div>
      <p className="text-[12.5px] text-muted-foreground">
        {plural(counts.kept, 'crawler request')} in {plural(counts.lines, 'line')}.{found.repeats > 0 && ` ${count(found.repeats)} counted before.`}{found.late > 0 && ` ${count(found.late)} left out, as that day was counted long ago.`}{out && ` Left out: ${out}.`}
      </p>
      {file.error && <p className="text-[12.5px] text-over">{file.error}</p>}
    </li>
  )
}

export function CrawlerData({ site, close }: { site: Site; close: () => void }) {
  const picker = useRef<HTMLInputElement>(null)
  const [sending, setSending] = useState('')
  const [asking, setAsking] = useState<'replace' | 'stop' | ''>('')
  const [working, setWorking] = useState(false)
  const [connecting, setConnecting] = useState(false)
  // Kept here, as connecting a site with no address yet swaps the form for the list of ways to send.
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [every, setEvery] = useState(5_000)
  const base = `/sites/${site.id}/crawler-log`
  const { data, error: missing, reload, set } = useLoad(() => api.get<CrawlerLog>(base), [site.id], every)
  const wanted = sending || busy(data) ? 2_000 : 5_000
  if (wanted !== every) setEvery(wanted)

  const add = async (file: globalThis.File) => {
    setError('')
    setSending(file.name)
    try {
      await api.sendFile<LogFile>(`${base}/files?${new URLSearchParams({ name: file.name })}`, file)
    } catch (e) {
      setError(failed(e))
    }
    setSending('')
    void reload()
  }
  const connected = (said: CrawlersConnected) => {
    set(said.log)
    setNote(said.note)
  }
  const change = async (how: () => Promise<CrawlerLog>) => {
    setError('')
    setWorking(true)
    try {
      set(await how())
      setAsking('')
    } catch (e) {
      setError(failed(e))
    }
    setWorking(false)
  }
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !sending) close() }}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] gap-5 overflow-y-auto p-5 [--dialog-gap:1.25rem] text-[13.5px] sm:max-w-[640px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold leading-snug">Crawler data</DialogTitle>
          <DialogDescription>It has to come from your server or what is in front of it, as most crawlers never run a script on the page. Visits by people are dropped as they arrive.</DialogDescription>
        </DialogHeader>
        {error && <Notice tone="over">{error}</Notice>}
        {missing && !data && <Notice tone="over">{missing.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
        <section className="min-w-0">
          <h3 className="font-medium">Add a log file</h3>
          <p className="mb-2.5 text-muted-foreground">From Apache, Nginx or Cloudflare, or JSON on each line. It can be gzipped. Adding the same one again counts nothing twice.</p>
          <input ref={picker} type="file" className="sr-only" aria-label="Log file" tabIndex={-1} onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void add(file) }} />
          <button type="button" className={primary} disabled={!!sending} onClick={() => picker.current?.click()}><Upload aria-hidden className="size-4" />{sending ? 'Sending…' : 'Choose a file'}</button>
          {data && data.uploads.length > 0 && <ul aria-label="Log files" className="mt-2 divide-y">{data.uploads.map((u) => <File key={u.id} file={u} />)}</ul>}
        </section>
        <section className="min-w-0">
          <h3 className="font-medium">Send it from your server</h3>
          {note && <div className="my-2.5"><Notice>{note}</Notice></div>}
          {!data ? !missing && <p className="text-muted-foreground">Loading…</p> : !data.on ? (
            <>
              <p className="mb-2.5 text-muted-foreground">This site gets an address and a secret of its own. You then choose what sends to it: Cloudflare, WordPress, or your server’s own log.</p>
              <div className="flex flex-wrap gap-2">
                {!connecting && <button type="button" className={primary} disabled={working} onClick={() => setConnecting(true)}>{data.cloudflare ? 'Cloudflare' : 'Connect Cloudflare'}</button>}
                <button type="button" className="btn max-sm:h-10" disabled={working} onClick={() => void change(() => api.post<CrawlerLog>(base))}>Create an address</button>
              </div>
              {connecting && <div className="mt-3"><ConnectCloudflare site={site} log={data} done={connected} focus /></div>}
            </>
          ) : (
            <div className="space-y-3">
              <p role="status" className="flex items-baseline gap-2 text-muted-foreground"><span aria-hidden className={`size-2 flex-none rounded-full ${data.received_at ? 'bg-good' : 'bg-warn'}`} /><span>{!data.received_at ? 'Waiting for the first data. This says so when it arrives.' : <>Last arrived {momentName(data.received_at)} UTC{data.received && `, with ${plural(data.received.kept, 'crawler request')} in ${plural(data.received.lines, 'line')}`}.{data.received && leftOut(data.received) && ` Left out: ${leftOut(data.received)}.`}</>}</span></p>
              {data.secret ? <CrawlerSenders site={site} log={data} connected={connected} /> : <Notice>The secret can’t be read any more, as this install’s keys changed. What sends with it still works. Make a new one to see it.</Notice>}
              {asking ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="mr-auto">{asking === 'replace' ? 'Whatever sends with the secret now is turned away until it has the new one.' : 'Nothing more is taken at this address. What came in stays.'}</span>
                  <button type="button" className="btn max-sm:h-10" disabled={working} onClick={() => setAsking('')}>Cancel</button>
                  <button type="button" className={primary} disabled={working} onClick={() => void change(() => (asking === 'replace' ? api.post<CrawlerLog>(`${base}/secret`) : api.delete<CrawlerLog>(base)))}>{asking === 'replace' ? 'Make a new secret' : 'Stop taking data'}</button>
                </div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn max-sm:h-10" onClick={() => setAsking('replace')}>New secret</button>
                  <button type="button" className="btn max-sm:h-10" onClick={() => setAsking('stop')}>Stop taking data</button>
                </div>
              )}
            </div>
          )}
        </section>
      </DialogContent>
    </Dialog>
  )
}
