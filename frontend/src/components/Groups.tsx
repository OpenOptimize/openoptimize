import { useEffect, useState } from 'react'
import { Check, Folder, Pencil, Plus, Tag as TagIcon, Trash2 } from 'lucide-react'
import { Notice } from '@/components/Head'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { api, ApiError } from '@/lib/api'
import type { BriefRow, Group } from '@/lib/types'

export type Kind = 'folders' | 'tags'
const noun = { folders: 'folder', tags: 'tag' } as const

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback)

/** The workspace's folders and tags, by name, with how many briefs each has. */
export function useGroups() {
  const [folders, setFolders] = useState<Group[]>([])
  const [tags, setTags] = useState<Group[]>([])
  const [loaded, setLoaded] = useState(false)
  const reload = async () => {
    try {
      const [f, t] = await Promise.all([api.get<Group[]>('/folders'), api.get<Group[]>('/tags')])
      setFolders(f)
      setTags(t)
    } catch {
      // The list still works without them; the filters just offer nothing to pick.
    } finally {
      setLoaded(true)
    }
  }
  useEffect(() => { void reload() }, [])
  return { folders, tags, loaded, reload }
}

/** A brief's folder and tags, small, beside its name in the list. */
export function GroupChips({ brief }: { brief: BriefRow }) {
  const shown = brief.tags.slice(0, 2)
  const more = brief.tags.length - shown.length
  return (
    <>
      {brief.folder && (
        <span className="flex max-w-[140px] flex-none items-center gap-1 rounded-md border px-1.5 text-[11px] font-normal leading-[18px] text-muted-foreground">
          <Folder className="size-3 flex-none" /><span className="truncate">{brief.folder.name}</span>
        </span>
      )}
      {shown.map((t) => (
        <span key={t.id} className="flex max-w-[120px] flex-none items-center gap-1 rounded-md bg-muted px-1.5 text-[11px] font-normal leading-[18px] text-muted-foreground group-hover:bg-background">
          <TagIcon className="size-3 flex-none" /><span className="truncate">{t.name}</span>
        </span>
      ))}
      {more > 0 && <span className="flex-none text-[11px] font-normal text-muted-foreground">+{more}</span>}
    </>
  )
}

/** A name field and an Add button, for a new folder or tag. */
function AddGroup({ kind, onAdded }: { kind: Kind; onAdded: (made: Group) => void }) {
  const [name, setName] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const add = async () => {
    if (!name.trim()) return
    try {
      const made = await api.post<Group>(`/${kind}`, { name })
      setName('')
      setProblem(null)
      onAdded(made)
    } catch (e) {
      setProblem(message(e, `Could not add the ${noun[kind]}.`))
    }
  }
  return (
    <div className="grid gap-1.5">
      <div className="flex gap-2">
        <input
          value={name}
          maxLength={60}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void add() } }}
          placeholder={kind === 'folders' ? 'New folder, such as a client' : 'New tag, such as a campaign'}
          aria-label={`New ${noun[kind]} name`}
          className="h-8 min-w-0 flex-1 rounded-lg border bg-background px-2 outline-none focus:ring-2 focus:ring-ring"
        />
        <button onClick={() => void add()} disabled={!name.trim()} className="flex h-8 flex-none items-center gap-1.5 rounded-lg border px-3 font-medium hover:bg-accent disabled:opacity-40">
          <Plus className="size-4" />Add
        </button>
      </div>
      {problem && <p role="alert" className="text-[12.5px] text-destructive">{problem}</p>}
    </div>
  )
}

function GroupList({ kind, items, onChange }: { kind: Kind; items: Group[]; onChange: () => Promise<void> }) {
  const [renaming, setRenaming] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<Group | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const rename = async (g: Group, name: string) => {
    setRenaming(null)
    if (!name.trim() || name.trim() === g.name) return
    try {
      await api.patch(`/${kind}/${g.id}`, { name })
      setProblem(null)
      await onChange()
    } catch (e) {
      setProblem(message(e, `Could not rename the ${noun[kind]}.`))
    }
  }
  const remove = async (g: Group) => {
    setDeleting(null)
    try {
      await api.delete(`/${kind}/${g.id}`)
      setProblem(null)
      await onChange()
    } catch (e) {
      setProblem(message(e, `Could not delete the ${noun[kind]}.`))
    }
  }
  const Icon = kind === 'folders' ? Folder : TagIcon
  return (
    <section className="grid gap-2">
      <h3 className="font-semibold">{kind === 'folders' ? 'Folders' : 'Tags'}</h3>
      {items.length === 0 && <p className="text-muted-foreground">{kind === 'folders' ? 'No folders yet.' : 'No tags yet.'}</p>}
      {items.length > 0 && (
        <ul className="grid max-h-[220px] gap-0.5 overflow-y-auto">
          {items.map((g) => (
            <li key={g.id} className="group flex h-9 items-center gap-2 rounded-lg px-2 hover:bg-muted">
              <Icon className="size-3.5 flex-none text-muted-foreground" />
              {renaming === g.id ? (
                <input
                  autoFocus
                  defaultValue={g.name}
                  maxLength={60}
                  aria-label={`Name for ${g.name}`}
                  onFocus={(e) => e.currentTarget.select()}
                  onBlur={(e) => void rename(g, e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') e.currentTarget.blur()
                    if (e.key === 'Escape') setRenaming(null)
                  }}
                  className="h-7 min-w-0 flex-1 rounded-md border bg-background px-2 outline-none focus:ring-2 focus:ring-ring"
                />
              ) : (
                <span className="min-w-0 flex-1 truncate">{g.name}</span>
              )}
              {deleting?.id === g.id ? (
                <span className="flex flex-none items-center gap-1.5">
                  <span className="text-[12.5px] text-muted-foreground">Delete? Its briefs stay.</span>
                  <button onClick={() => void remove(g)} className="h-7 rounded-md bg-destructive px-2 font-semibold text-white hover:opacity-90">Delete</button>
                  <button onClick={() => setDeleting(null)} className="h-7 rounded-md border px-2 hover:bg-accent">Cancel</button>
                </span>
              ) : (
                <>
                  <span className="flex-none text-[12.5px] tabular-nums text-muted-foreground">{g.briefs ?? 0} {g.briefs === 1 ? 'brief' : 'briefs'}</span>
                  <button aria-label={`Rename ${g.name}`} title="Rename" onClick={() => setRenaming(g.id)} className="grid size-7 flex-none place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"><Pencil className="size-3.5" /></button>
                  <button aria-label={`Delete ${g.name}`} title="Delete" onClick={() => setDeleting(g)} className="grid size-7 flex-none place-items-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"><Trash2 className="size-3.5" /></button>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {problem && <p role="alert" className="text-[12.5px] text-destructive">{problem}</p>}
      <AddGroup kind={kind} onAdded={() => void onChange()} />
    </section>
  )
}

/** Make, rename and delete the workspace's folders and tags. */
export function OrganiseDialog({ open, onOpenChange, folders, tags, onChange }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  folders: Group[]
  tags: Group[]
  onChange: () => Promise<void>
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="gap-5 p-5 text-[13.5px] sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Folders and tags</DialogTitle>
          <DialogDescription className="text-[13.5px]">
            Group briefs by client or site with folders, and by campaign or anything else with tags. A brief sits in one folder and can carry several tags. Deleting a folder or tag never deletes its briefs.
          </DialogDescription>
        </DialogHeader>
        <GroupList kind="folders" items={folders} onChange={onChange} />
        <GroupList kind="tags" items={tags} onChange={onChange} />
        <DialogFooter>
          <button onClick={() => onOpenChange(false)} className="h-8 rounded-lg border px-3 font-medium hover:bg-accent">Done</button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Put one brief in a folder and choose its tags. */
export function FilingDialog({ brief, folders, tags, onClose, onSaved, onGroupsChanged }: {
  brief: BriefRow | null
  folders: Group[]
  tags: Group[]
  onClose: () => void
  onSaved: () => Promise<void>
  onGroupsChanged: () => Promise<void>
}) {
  const [folder, setFolder] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const [problem, setProblem] = useState<string | null>(null)
  useEffect(() => {
    setFolder(brief?.folder?.id ?? '')
    setChosen(brief?.tags.map((t) => t.id) ?? [])
    setProblem(null)
  }, [brief])

  const toggle = (id: string) => setChosen((now) => (now.includes(id) ? now.filter((t) => t !== id) : [...now, id]))
  const save = async () => {
    if (!brief) return
    try {
      await api.patch(`/briefs/${brief.id}`, { folder: folder || null, tags: chosen })
      onClose()
      await onSaved()
    } catch (e) {
      setProblem(message(e, 'Could not save. Try again.'))
    }
  }
  const name = brief ? brief.title || brief.keyword : ''

  return (
    <Dialog open={brief !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="gap-4 p-5 text-[13.5px] sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold">Folder and tags</DialogTitle>
          <DialogDescription className="text-[13.5px]">For "{name}". This only groups the brief: its terms and score stay the same.</DialogDescription>
        </DialogHeader>
        <label className="grid gap-1.5">
          <span className="font-semibold">Folder</span>
          <select value={folder} onChange={(e) => setFolder(e.target.value)} className="h-8 rounded-lg border bg-transparent px-2">
            <option value="">No folder</option>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
        </label>
        <AddGroup kind="folders" onAdded={(made) => { setFolder(made.id); void onGroupsChanged() }} />
        <fieldset className="grid gap-1.5">
          <legend className="mb-1.5 font-semibold">Tags</legend>
          {tags.length === 0 ? <p className="text-muted-foreground">No tags yet.</p> : (
            <div className="flex max-h-[160px] flex-wrap gap-1.5 overflow-y-auto">
              {tags.map((t) => {
                const on = chosen.includes(t.id)
                return (
                  <button key={t.id} aria-pressed={on} onClick={() => toggle(t.id)} className={`flex h-7 items-center gap-1 rounded-md border px-2 ${on ? 'border-foreground bg-accent font-medium' : 'text-muted-foreground hover:bg-accent hover:text-foreground'}`}>
                    {on ? <Check className="size-3.5" /> : <TagIcon className="size-3.5" />}{t.name}
                  </button>
                )
              })}
            </div>
          )}
        </fieldset>
        <AddGroup kind="tags" onAdded={(made) => { setChosen((now) => [...now, made.id]); void onGroupsChanged() }} />
        {problem && <Notice tone="over">{problem}</Notice>}
        <DialogFooter>
          <button onClick={onClose} className="h-8 rounded-lg border px-3 font-medium hover:bg-accent">Cancel</button>
          <button onClick={() => void save()} className="h-8 rounded-lg bg-primary px-3 font-semibold text-primary-foreground hover:opacity-90">Save</button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
