// One page beside the Core Web Vitals list, on a phone and on a computer.
import { useEffect, useRef } from 'react'
import { ExternalLink, X } from 'lucide-react'
import { Notice } from '@/components/Head'
import { api } from '@/lib/api'
import { count, shortAddress } from '@/lib/sites'
import type { Site, VitalsForm, VitalsPage } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'
import { Figures } from './VitalsParts'

export const FORMS: Record<VitalsForm, string> = { phone: 'Phone', desktop: 'Desktop' }

export function VitalsPanel({ site, id, form, over, every, close }: { site: Site; id: string; form: VitalsForm; over: boolean; every: number | null; close: () => void }) {
  const closer = useRef<HTMLButtonElement>(null)
  useEffect(() => closer.current?.focus({ preventScroll: true }), [id])
  const { data: found, error, reload } = useLoad(() => api.get<VitalsPage>(`/sites/${site.id}/web-vitals/pages/${id}`), [id], every)
  // Until the next page has loaded, this still holds the one before.
  const data = found?.id === id ? found : undefined
  const address = data ? shortAddress(data.address, site.home) : ''
  const title = data ? data.title || address : 'Page'
  const forms: VitalsForm[] = form === 'phone' ? ['phone', 'desktop'] : ['desktop', 'phone']
  return (
    <>
      {over && <div className="fixed inset-0 z-30 bg-black/50" onClick={close} aria-hidden />}
      <aside
        aria-label={`Details for ${title}`}
        onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) close() }}
        className={over ? 'fixed inset-y-0 right-0 z-40 w-[min(440px,100vw)] overflow-y-auto bg-panel max-sm:w-full' : 'w-[400px] flex-none overflow-y-auto border-l'}
      >
        <div className="flex items-start gap-3 px-5 pb-4 pt-4">
          <div className="min-w-0 flex-1">
            {data && <h2 className="wrap-anywhere text-[17px] font-semibold leading-snug tracking-[-0.01em]">{title}</h2>}
            {data && <a href={data.address} target="_blank" rel="noreferrer" className="mt-0.5 inline-flex max-w-full items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground"><span className="wrap-anywhere">{address}</span><ExternalLink aria-hidden className="size-3 flex-none" /></a>}
          </div>
          <button ref={closer} aria-label="Close" className="tool tool-touch flex-none" onClick={close}><X className="size-4" /></button>
        </div>
        <div className="space-y-6 px-5 pb-6">
          {error && <Notice tone="over">{error.message}<button className="ml-2 font-semibold underline underline-offset-2" onClick={() => void reload()}>Try again</button></Notice>}
          {!error && !data && <p className="text-muted-foreground">Loading…</p>}
          {data && forms.map((f) => (
            <section key={f} aria-label={FORMS[f]}>
              <h3 className="mb-1 font-medium text-muted-foreground">{FORMS[f]}</h3>
              <Figures of={data[f]} height={90} />
              {data[f].measured && <p className="mt-2 wrap-anywhere text-[12.5px] text-muted-foreground">These are for {shortAddress(data[f].measured, site.home)}, with every address that differs only after the “?”.</p>}
            </section>
          ))}
          {data && (
            <div>
              {data.clicks !== null && <p className="mb-3 text-muted-foreground">{count(data.clicks)} clicks in the last 28 days with figures.</p>}
              <a href={`https://pagespeed.web.dev/analysis?${new URLSearchParams({ url: data.address })}`} target="_blank" rel="noreferrer" className="btn max-sm:h-10!">See what slows it down<ExternalLink aria-hidden className="size-3.5" /></a>
              <p className="mt-2 text-[12.5px] text-muted-foreground">Opens Google’s PageSpeed Insights, which tests the page.</p>
            </div>
          )}
        </div>
      </aside>
    </>
  )
}
