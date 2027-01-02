// The name, logo and color on what this workspace shares (decision 0235).
import { useEffect, useId, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { Notice } from '@/components/Head'
import { primary } from '@/components/site/bits'
import { Branded, BrandHead } from '@/components/view/Brand'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import { contrast, PANELS } from '@/lib/contrast'
import type { Brand } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const MOST = 1024 * 1024
const isColor = (text: string) => /^#[0-9a-f]{6}$/i.test(text)

const read = (file: File) => new Promise<string>((done, failed) => {
  const reader = new FileReader()
  reader.onload = () => done(String(reader.result))
  reader.onerror = () => failed(reader.error)
  reader.readAsDataURL(file)
})

export function BrandSettings() {
  const { data, error } = useLoad(() => api.get<Brand>('/brand'), [])
  return data ? <Form was={data} /> : <p className="text-muted-foreground">{error ? error.message : 'Loading…'}</p>
}

function Form({ was }: { was: Brand }) {
  const [saved, setSaved] = useState(was)
  const [name, setName] = useState(was.name)
  const [accent, setAccent] = useState(was.accent)
  const [logo, setLogo] = useState(was.logo)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)
  const id = useId()
  // Each button goes once it is pressed, so the field it emptied is next.
  const file = useRef<HTMLInputElement>(null)
  const text = useRef<HTMLInputElement>(null)
  const color = accent.trim()
  const changed = name !== saved.name || color.toLowerCase() !== saved.accent || logo !== saved.logo
  useEffect(() => { if (changed) setDone(false) }, [changed])

  const pick = async (e: ChangeEvent<HTMLInputElement>) => {
    const chosen = e.target.files?.[0]
    e.target.value = ''
    if (!chosen) return
    if (chosen.size > MOST) return setError('Choose a picture under 1 MB.')
    setError('')
    try { setLogo(await read(chosen)) } catch { setError('That file couldn’t be read. Choose it again.') }
  }
  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (color && !isColor(color)) return setError('Write the color as # and six letters or digits, like #0a66c2.')
    setBusy(true)
    setError('')
    try {
      const now = await api.put<Brand>('/brand', { name, accent: color, ...(logo !== saved.logo ? { logo } : {}) })
      setSaved(now)
      setName(now.name)
      setAccent(now.accent)
      setLogo(now.logo)
      setDone(true)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Couldn’t save your brand. Try again.')
    }
    setBusy(false)
  }
  const shown: Brand = { name, accent: isColor(color) ? color : '', logo, logo_light: logo === saved.logo && saved.logo_light }
  const moved = shown.accent ? (['light', 'dark'] as const).filter((t) => contrast(shown.accent, PANELS[t]) < 4.5) : []

  return (
    <form onSubmit={(e) => void save(e)} className="grid grid-cols-[minmax(0,1fr)] gap-5 text-[13.5px]">
      <p className="text-muted-foreground">Shown at the top of links to a site’s data and reports. Leave it all empty to show nothing.</p>
      <label className="grid gap-1.5">
        <span className="font-medium">Name</span>
        <Input value={name} maxLength={60} onChange={(e) => setName(e.target.value)} className="h-9 max-w-[320px] max-sm:h-10" />
      </label>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}l`} className="font-medium">Logo</label>
        <div className="flex flex-wrap items-center gap-2">
          <input ref={file} id={`${id}l`} type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => void pick(e)} className="w-[260px] max-w-full text-muted-foreground file:mr-3 file:h-8 file:cursor-pointer file:rounded-[10px] file:border file:bg-transparent file:px-3 file:text-foreground max-sm:file:h-10" />
          {logo && <button type="button" className="btn max-sm:h-10" onClick={() => { setLogo(''); file.current?.focus() }}>Remove logo</button>}
        </div>
        <p className="text-[12.5px] text-muted-foreground">PNG, JPEG or WebP, under 1 MB. One with no background looks best.</p>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor={`${id}c`} className="font-medium">Color</label>
        <div className="flex items-center gap-2">
          <input type="color" aria-label="Choose a color" value={shown.accent || '#d6146f'} onChange={(e) => setAccent(e.target.value)} className="h-9 w-11 cursor-pointer rounded-lg border bg-transparent p-1 max-sm:h-10" />
          <Input ref={text} id={`${id}c`} value={accent} maxLength={7} placeholder="#d6146f" onChange={(e) => setAccent(e.target.value)} className="h-9 w-[110px] max-sm:h-10" />
          {accent && <button type="button" className="btn max-sm:h-10" onClick={() => { setAccent(''); text.current?.focus() }}>Use the usual one</button>}
        </div>
        {moved.length > 0 && <p className="text-[12.5px] text-muted-foreground">Too faint to read {moved.length === 2 ? 'on either background' : moved[0] === 'light' ? 'on white' : 'on dark'}, so a {moved[0] === 'light' ? 'darker' : 'lighter'} one is used there.</p>}
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
        <span className="font-medium">How it looks</span>
        <div className="grid grid-cols-[minmax(0,1fr)] gap-2 sm:grid-cols-[repeat(2,minmax(0,1fr))]">
          {(['light', 'dark'] as const).map((theme) => (
            <div key={theme} role="group" aria-label={`On ${theme}`} data-preview={theme} className="rounded-[12px] border p-4" style={{ background: PANELS[theme], color: theme === 'light' ? '#111111' : '#f2f2f2' }}>
              <Branded brand={shown}><BrandHead brand={shown} /></Branded>
              {!shown.name && !shown.logo && !shown.accent && <span className="opacity-60">Nothing</span>}
            </div>
          ))}
        </div>
      </div>
      {error && <Notice tone="over">{error}</Notice>}
      <div className="flex items-center gap-3">
        <button disabled={busy || !changed} className={`${primary} max-sm:h-10`}>Save</button>
        <span role="status" className="text-muted-foreground">{done && !changed ? 'Saved' : ''}</span>
      </div>
    </form>
  )
}
