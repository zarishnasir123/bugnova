import { useState } from 'react'
import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor, useDraggable, useDroppable, useSensor, useSensors,
} from '@dnd-kit/core'
import type { DragEndEvent } from '@dnd-kit/core'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, GripVertical, Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { api, apiError } from '@/api/client'
import { Notice, PageHeader, StatusBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/auth'
import { useProject } from '@/layouts/project-context'
import { IssueFilters, SeverityMark, useDebounced } from './common'
import { IssueDrawer } from './issue-detail'
import type { WorkflowKind } from './issue-detail'
import { bugEndpoint, displayLabel, getIssues, projectPath, statuses, statusLabel } from './model'
import type { BugStatus, Filters, Issue } from './model'

function DraggableIssue({ issue, canDrag, onOpen }: { issue: Issue; canDrag: boolean; onOpen: () => void }) {
  const project = useProject()
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, isDragging } = useDraggable({
    id: issue.id,
    disabled: !canDrag,
    data: { issue },
  })
  return (
    <article className={`issue-kanban-card${isDragging ? ' is-dragging' : ''}`} ref={setNodeRef}>
      <div className="issue-kanban-card-top">
        <span className="mono issue-identifier">{project.key}-{issue.id}</span>
        {canDrag && <button className="issue-drag-handle" type="button" aria-label={`Move ${project.key}-${issue.id}`}
          ref={setActivatorNodeRef} {...listeners} {...attributes}><GripVertical size={15} aria-hidden="true" /></button>}
      </div>
      <button className="issue-kanban-title" type="button" onClick={onOpen}>{issue.title}</button>
      <div className="issue-kanban-metadata">
        {issue.severity && <SeverityMark value={issue.severity} />}
        {issue.priority && <span className="muted issue-priority">{displayLabel(issue.priority)} priority</span>}
      </div>
      <div className="issue-kanban-card-footer">
        <span className="muted">{issue.assignee_username ?? 'Unassigned'}</span>
        {issue.fix_attempt > 0 && <span className="mono muted">Fix #{issue.fix_attempt}</span>}
      </div>
    </article>
  )
}

function Lane({ status, filters, canDrag, open }: { status: BugStatus; filters: Filters; canDrag: (issue: Issue) => boolean; open: (issue: Issue) => void }) {
  const project = useProject()
  const [page, setPage] = useState(1)
  const { isOver, setNodeRef } = useDroppable({ id: status })
  const criteria = { ...filters, status }
  const query = useQuery({
    queryKey: ['project', project.id, 'bugs', criteria, page],
    queryFn: ({ signal }) => getIssues(project.id, criteria, page, signal),
    placeholderData: keepPreviousData,
  })
  return (
    <section ref={setNodeRef} className={`issue-kanban-lane${isOver ? ' is-over' : ''}`} aria-label={statusLabel[status]}>
      <div className="issue-kanban-lane-header"><StatusBadge status={status} /><span className="mono muted">{query.data?.count ?? '—'}</span></div>
      <div className="issue-kanban-cards" aria-busy={query.isFetching}>
        {query.isPending && <div className="issue-lane-skeleton" role="status" aria-label={`Loading ${statusLabel[status]} issues`}><span /><span /></div>}
        {query.isError && <div className="stack"><Notice tone="error">{apiError(query.error).message}</Notice><Button variant="outline" size="sm" onClick={() => { if (page > 1) setPage(page - 1); else void query.refetch() }}>Retry</Button></div>}
        {query.data?.results.map((issue) => <DraggableIssue key={issue.id} issue={issue} canDrag={canDrag(issue)} onOpen={() => open(issue)} />)}
        {query.data?.count === 0 && <p className="muted issue-kanban-empty">No issues</p>}
      </div>
      {query.data && query.data.total_pages > 1 && <div className="issue-kanban-pagination">
        <Button variant="ghost" size="icon" aria-label={`Previous ${statusLabel[status]} page`} onClick={() => setPage(page - 1)} disabled={page <= 1}><ChevronLeft size={15} /></Button>
        <span className="mono muted">{query.data.page}/{query.data.total_pages}</span>
        <Button variant="ghost" size="icon" aria-label={`Next ${statusLabel[status]} page`} onClick={() => setPage(page + 1)} disabled={page >= query.data.total_pages}><ChevronRight size={15} /></Button>
      </div>}
    </section>
  )
}

function BoardWorkspace() {
  const project = useProject()
  const { user } = useAuth()
  const cache = useQueryClient()
  const [filters, setFilters] = useState<Filters>({})
  const [drawer, setDrawer] = useState<{ issue: Issue; action?: WorkflowKind } | null>(null)
  const [dragging, setDragging] = useState<Issue | null>(null)
  const search = useDebounced(filters.search ?? '')
  const boardFilters = { ...filters, search }
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor),
  )
  const start = useMutation({
    mutationFn: (issue: Issue) => api.post(`${bugEndpoint(project.id, issue.id)}start/`),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: ['project', project.id] })
      toast.success('Work started')
    },
    onError: (error) => toast.error(apiError(error).message),
  })
  function actionFor(issue: Issue, target: BugStatus): WorkflowKind | undefined {
    if (project.role === 'LEAD' && issue.status === 'NEW' && target === 'TRIAGED') return 'triage'
    if (project.role === 'DEVELOPER' && issue.assignee_id === user?.id) {
      if (issue.status === 'TRIAGED' && target === 'IN_PROGRESS') return 'start'
      if (issue.status === 'IN_PROGRESS' && target === 'READY_FOR_QA') return 'submit-fix'
    }
    if (project.role === 'QA' && issue.status === 'READY_FOR_QA') {
      if (target === 'CLOSED') return 'verify-pass'
      if (target === 'IN_PROGRESS') return 'verify-fail'
    }
    if ((project.role === 'QA' || project.role === 'LEAD') && issue.status === 'CLOSED' && target === 'IN_PROGRESS') return 'reopen'
    return undefined
  }
  function onDragEnd({ active, over }: DragEndEvent) {
    setDragging(null)
    const issue = active.data.current?.issue as Issue | undefined
    if (!issue || !over || issue.status === over.id) return
    const action = actionFor(issue, over.id as BugStatus)
    if (!action) {
      toast.error('That transition is unavailable for this issue or project role.')
      return
    }
    if (action === 'start') {
      if (!start.isPending) start.mutate(issue)
      return
    }
    setDrawer({ issue, action })
  }
  return (
    <div className="stack issue-board-page">
      <PageHeader title="Issue board" description="Track each workflow stage and move issues using the actions available to your role.">
        <Button asChild><Link to={`${projectPath(project.id)}/issues/new`}><Plus size={16} /> Report issue</Link></Button>
      </PageHeader>
      <div className="panel issue-board-toolbar">
        <IssueFilters compact hideStatus value={filters} onChange={(key, value) => setFilters((old) => ({ ...old, [key]: value }))} onClear={() => setFilters({})} />
      </div>
      <DndContext sensors={sensors}
        onDragStart={(event) => setDragging((event.active.data.current?.issue as Issue | undefined) ?? null)}
        onDragCancel={() => setDragging(null)}
        onDragEnd={onDragEnd}>
        <div className="issue-kanban-board">
          {statuses.map((status) => <Lane
            key={`${status}:${JSON.stringify(boardFilters)}`}
            status={status}
            filters={boardFilters}
            canDrag={(issue) => !start.isPending && statuses.some((target) => Boolean(actionFor(issue, target)))}
            open={(issue) => setDrawer({ issue })}
          />)}
        </div>
        <DragOverlay dropAnimation={null}>
          {dragging && <div className="issue-kanban-card issue-drag-overlay" aria-hidden="true">
            <span className="mono issue-identifier">{project.key}-{dragging.id}</span>
            <p>{dragging.title}</p>
          </div>}
        </DragOverlay>
      </DndContext>
      <IssueDrawer issue={drawer?.issue ?? null} action={drawer?.action} onClose={() => setDrawer(null)} />
    </div>
  )
}

export function BoardPage() {
  const { id } = useProject()
  return <BoardWorkspace key={id} />
}
