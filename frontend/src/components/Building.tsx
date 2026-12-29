import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { JSONContent } from '@tiptap/react'
import { Minus, Plus } from 'lucide-react'
import { api, ApiError } from '@/lib/api'
import { markRead } from '@/lib/brief-read'
import type { SaveState } from '@/lib/autosave'
import type { ImageAddresses } from '@/lib/image-address'
import type { BriefFull, WriterBrief } from '@/lib/types'
import { useWriterBriefEditor } from './Editor'
import { useGroups } from './Groups'
import { BuildState, freeze, saveText, trouble, useAutosave, useSaveBeforeLeaving } from './Workbench'
import { WriterBriefView } from './WriterBrief'

type Saver = { settle: () => Promise<void>; pending: () => boolean; discard: () => void; revision: () => number }

const RELOAD_AFTER = 2000

/** The writer's instructions, saved as they are typed. The saver is handed up, so the screen can wait for it. */
function Instructions({ kept, locked, readAs, save, addresses, onSaver, onState }: {
  kept: WriterBrief
  /** Takes no more words for now: the brief is being opened without what is not saved. */
  locked: boolean
  /** The name this browser remembers reading it under. */
  readAs: string
  save: (doc: JSONContent, revision: number) => Promise<{ revision: number }>
  addresses: ImageAddresses
  onSaver: (saver: Saver) => void
  onState: (state: SaveState, reason: string) => void
}) {
  const saver = useAutosave<JSONContent>(kept.revision, async (doc: JSONContent, revision: number) => {
    const saved = await save(doc, revision)
    // The whole of it is on this screen, so the finished brief need not point it out as new.
    markRead(readAs, saved.revision)
    return saved
  })
  const editor = useWriterBriefEditor({ doc: kept.doc, editable: true, onChange: saver.changed, addresses })
  const conflict = saver.state === 'conflict'
  useEffect(() => {
    if (!editor) return
    if (conflict) freeze(editor)
    else editor.setEditable(!locked, false)
  }, [editor, conflict, locked])
  // Before anything can be typed, and each time this copy replaces another.
  useEffect(() => onSaver(saver), []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => onState(saver.state, saver.reason), [saver.state, saver.reason]) // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="box flex h-[280px] flex-col overflow-hidden">{editor && <WriterBriefView editor={editor} canEdit={!locked && !conflict} />}</div>
}

/**
 * A brief being built, or one whose build failed, with what can be set meanwhile (decision 0100).
 * When the build is done this screen stays until everything typed is saved, then loads the brief
 * again, so it opens with it, and hands it to `onOpen`.
 */
export function Building({ brief, changes, addresses, saveInstructions, onOpen, onGone, onDelete, children }: {
  brief: BriefFull
  /** May set the folder and target too, not only write the instructions. */
  changes: boolean
  addresses: ImageAddresses
  saveInstructions: (doc: JSONContent, revision: number) => Promise<{ revision: number }>
  onOpen: (brief: BriefFull) => void
  /** The brief was deleted somewhere else, so there is nothing to open. */
  onGone: () => void
  /** Deletes the brief and leaves. `gone` is called in between: from then on there is nothing to save to. */
  onDelete: (gone: () => void) => Promise<void>
  /** What a failed build offers, beside Delete. */
  children?: ReactNode
}) {
  const failed = brief.status === 'failed'
  const over = !failed && brief.status !== 'queued' && brief.status !== 'building'

  const [instructions, setInstructions] = useState<{ state: SaveState; reason: string }>({ state: 'saved', reason: '' })
  const writer = useRef<Saver | null>(null)
  // Someone else's newer copy replaces this one while nothing here is waiting to be saved.
  const [kept, setKept] = useState(brief.writer_brief)
  const newer = brief.writer_brief.revision > Math.max(kept.revision, writer.current?.revision() ?? 0) && !writer.current?.pending()
  useEffect(() => { if (newer) setKept(brief.writer_brief) }, [newer, brief.writer_brief])

  // Null until changed here, so what someone else sets meanwhile still shows.
  const [folder, setFolder] = useState<string | null>(null)
  const [target, setTarget] = useState<number | null>(null)
  const patch = (change: object) => api.patch(`/briefs/${brief.id}`, change).then(() => ({ revision: 0 }))
  const folderSave = useAutosave<{ folder: string | null }>(0, patch)
  const targetSave = useAutosave<{ target: number }>(0, patch)
  const { folders } = useGroups(changes)
  const folderNow = folder ?? brief.folder?.id ?? ''
  const targetNow = target ?? brief.target
  // The brief's own folder is offered before the list has loaded, or the box would say it has none.
  const offered = brief.folder && !folders.some((f) => f.id === brief.folder!.id) ? [brief.folder, ...folders] : folders
  // Once saved, each is given back to the brief, so a later change made somewhere else shows. The
  // first answer after a save may have been asked for before it, so the second is the one to trust.
  const answers = useRef(0)
  useEffect(() => {
    if (folderSave.pending() || targetSave.pending()) { answers.current = 0; return }
    answers.current += 1
    if (answers.current < 2) return
    setFolder(null)
    setTarget(null)
  }, [brief]) // eslint-disable-line react-hooks/exhaustive-deps
  const file = (id: string) => { answers.current = 0; setFolder(id); folderSave.changed({ folder: id || null }); void folderSave.settle() }
  const aim = (to: number) => { answers.current = 0; const next = Math.max(1, Math.min(100, to)); setTarget(next); targetSave.changed({ target: next }) }

  const [savers] = useState(() => [
    { settle: async () => writer.current?.settle(), pending: () => writer.current?.pending() ?? false, discard: () => writer.current?.discard() },
    folderSave,
    targetSave,
  ])
  useSaveBeforeLeaving(savers)

  const states = [instructions.state, folderSave.state, targetSave.state]
  const allSaved = states.every((s) => s === 'saved')
  const [tries, setTries] = useState(0)
  const open = useRef(onOpen)
  open.current = onOpen
  const lost = useRef(onGone)
  lost.current = onGone
  useEffect(() => {
    if (!over || !allSaved) return
    // Typing again changes `allSaved`, which stops this and waits for the words to be saved.
    let gone = false
    let timer: number | undefined
    void (async () => {
      try {
        await Promise.all(savers.map((s) => s.settle()))
        const next = await api.get<BriefFull>(`/briefs/${brief.id}`)
        if (!gone && !savers.some((s) => s.pending())) open.current(next)
      } catch (e) {
        if (gone) return
        if (e instanceof ApiError && e.status === 404) lost.current()
        else timer = window.setTimeout(() => setTries((n) => n + 1), RELOAD_AFTER)
      }
    })()
    return () => { gone = true; window.clearTimeout(timer) }
  }, [over, allSaved, tries, brief.id, savers])

  // While it opens nothing here takes a change, so nothing can be lost that was not agreed to.
  const [opening, setOpening] = useState(false)
  const openAnyway = async () => {
    if (!window.confirm('What is not saved here will be lost. Open anyway?')) return
    setOpening(true)
    try {
      const next = await api.get<BriefFull>(`/briefs/${brief.id}`)
      savers.forEach((s) => s.discard())
      open.current(next)
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        savers.forEach((s) => s.discard())
        lost.current()
      } else setOpening(false)
    }
  }
  const [notDeleted, setNotDeleted] = useState(false)
  const remove = async () => {
    setNotDeleted(false)
    // Settled first: a save sent after the brief is gone would fail and ask about losing it.
    await Promise.all(savers.map((s) => s.settle()))
    try {
      // Dropped only once it is deleted. If that fails the brief is still here to be written in.
      await onDelete(() => savers.forEach((s) => s.discard()))
    } catch {
      setNotDeleted(true)
    }
  }

  const wrong = states.some(trouble)
  const why = instructions.state === 'conflict'
    ? 'Your instructions are not saved: they were changed somewhere else. Copy what you want to keep.'
    : instructions.state === 'refused' ? `Your instructions are not saved: ${instructions.reason}`
    : trouble(instructions.state) ? 'Your instructions are not saved. Trying again…'
    : trouble(folderSave.state) ? `The folder is not saved. ${folderSave.reason || 'Trying again…'}`
    : `The target score is not saved. ${targetSave.reason || 'Trying again…'}`
  const ready = brief.status === 'choosing' ? 'The pages are ready to choose' : 'The brief is ready'
  const progress = !over ? brief.progress : wrong ? `${ready}, waiting for this to be saved` : allSaved ? `${ready}. Opening it` : `${ready}. It opens once your last words are saved`

  return (
    <BuildState
      keyword={brief.keyword} status={failed ? 'failed' : over ? 'ready' : 'building'} progress={progress} error={brief.error}
      below={(
        <section className="mx-auto mt-9 w-full max-w-[620px] text-left" aria-labelledby="set-up-title">
          <div className="flex items-baseline gap-3">
            <h2 id="set-up-title" className="font-semibold">Set up this brief</h2>
            {!wrong && <span className="ml-auto flex-none text-[12.5px] text-muted-foreground" role="status">{allSaved ? 'Saved' : saveText.saving}</span>}
          </div>
          <p className="mt-0.5 text-[12.5px] text-muted-foreground">{failed ? 'What you set here is kept, for when the brief is built.' : 'Optional. It is saved as you go, and is there when the brief opens.'}</p>
          {wrong && (
            <div role="alert" className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-[10px] bg-(--over-bg) px-3.5 py-2.5 text-(--over-fg)">
              <span className="min-w-0 flex-1 max-sm:basis-full">{why}</span>
              {over && <button type="button" className="btn flex-none" disabled={opening} onClick={() => void openAnyway()}>Open without saving</button>}
            </div>
          )}
          {changes && (
            <div className="box mt-3 divide-y">
              <label className="flex items-center gap-4 px-4 py-2.5">
                <span className="w-28 flex-none font-medium">Folder</span>
                <select value={folderNow} disabled={opening} onChange={(e) => file(e.target.value)} className="h-8 min-w-0 flex-1 rounded-lg border bg-transparent px-2">
                  <option value="">No folder</option>
                  {offered.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                </select>
              </label>
              <div className="flex items-center gap-4 px-4 py-2.5">
                <span className="w-28 flex-none font-medium">Target score</span>
                <span className="flex items-center gap-1">
                  <button type="button" aria-label="Lower target" disabled={opening} className="grid size-8 place-items-center rounded-lg border hover:bg-accent" onClick={() => aim(targetNow - 5)}><Minus className="size-3.5" /></button>
                  <output aria-label="Target score" className="w-9 text-center font-semibold tabular-nums">{targetNow}</output>
                  <button type="button" aria-label="Raise target" disabled={opening} className="grid size-8 place-items-center rounded-lg border hover:bg-accent" onClick={() => aim(targetNow + 5)}><Plus className="size-3.5" /></button>
                </span>
              </div>
            </div>
          )}
          <h3 className="mb-1.5 mt-4 font-medium">Instructions for the writer</h3>
          <Instructions key={kept.revision} kept={kept} locked={opening} readAs={brief.id} save={saveInstructions} addresses={addresses} onSaver={(s) => { writer.current = s }} onState={(state, reason) => setInstructions({ state, reason })} />
        </section>
      )}
    >
      {failed && changes && (
        <div>
          <div className="flex justify-center gap-2">{children}<button className="btn" onClick={() => void remove()}>Delete</button></div>
          {notDeleted && <p role="alert" className="mt-2 text-[12.5px] text-over">The brief could not be deleted. Try again.</p>}
        </div>
      )}
    </BuildState>
  )
}
