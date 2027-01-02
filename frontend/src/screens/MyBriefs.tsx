import { useState } from 'react'
import { useNavigate } from 'react-router'
import { Head, Notice } from '@/components/Head'
import { Details, Heads, Row, Rows } from '@/components/Rows'
import { api, ApiError } from '@/lib/api'
import { ago } from '@/lib/format'
import { useSession } from '@/lib/session'
import type { MyBrief } from '@/lib/types'
import { useLoad } from '@/lib/useLoad'

const STATUS: Record<MyBrief['status'], string> = { queued: 'Building', building: 'Building', choosing: 'Choosing pages', ready: 'Ready', failed: 'Failed' }

/** Every brief given to this login as a guest, in every organization. Opening one in another
 * workspace moves the session there first: this is how a guest gets from one client to the next. */
export function MyBriefs() {
  const { workspace, switchTo } = useSession()
  const navigate = useNavigate()
  const { data, error, loading } = useLoad(() => api.get<MyBrief[]>('/my-briefs'), [])
  const [problem, setProblem] = useState('')

  const open = async (b: MyBrief) => {
    setProblem('')
    try {
      if (b.workspace_id !== workspace.id) await switchTo(b.workspace_id)
      navigate(`/briefs/${b.id}`)
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'Something went wrong. Try again.')
    }
  }

  return (
    <div className="card flex h-full flex-col overflow-hidden">
      <Head title="My briefs" sub="The briefs you have been given as a guest, in every organization you write for." />
      {(error || problem) && <div className="mx-6 mb-3 max-sm:mx-4"><Notice tone="over">{problem || error?.message}</Notice></div>}
      <Rows label="Briefs given to me" room={620} className="min-h-0 flex-1 overflow-auto px-3 pb-4">
        <Heads><span className="flex-1">Brief</span><span className="w-[200px]">Workspace</span><span className="w-[110px]">Status</span><span className="w-[104px] text-right">Updated</span></Heads>
          {data?.map((b) => (
            <Row key={b.id} onClick={() => void open(b)}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{b.title || b.keyword}</span>
                {b.title && b.title !== b.keyword && <span className="block truncate text-[12.5px] text-muted-foreground">{b.keyword}</span>}
              </span>
              <Details>
                <span className="w-[200px] min-w-0">
                  <span className="block truncate">{b.workspace}</span>
                  {b.organisation !== b.workspace && <span className="block truncate text-[12.5px] text-muted-foreground">{b.organisation}</span>}
                </span>
                <span className="w-[110px] text-muted-foreground">{STATUS[b.status]}</span>
                <span className="w-[104px] text-right text-muted-foreground">{ago(b.updated)}</span>
              </Details>
            </Row>
          ))}
        {!loading && data && data.length === 0 && <p className="px-6 py-16 text-center text-muted-foreground">No briefs have been given to you as a guest.</p>}
        {loading && !data && <p className="px-6 py-16 text-center text-muted-foreground">Loading…</p>}
      </Rows>
    </div>
  )
}
