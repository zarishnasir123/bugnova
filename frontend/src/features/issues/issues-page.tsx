import { useMemo, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { flexRender, getCoreRowModel, useReactTable } from '@tanstack/react-table'
import type { ColumnDef, VisibilityState } from '@tanstack/react-table'
import { Columns3, PanelRightOpen, Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { apiError } from '@/api/client'
import { EmptyState, Notice, PageHeader, StatusBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/auth'
import { useProject } from '@/layouts/project-context'
import { IssueFilters, IssuePagination, SeverityMark, useDebounced } from './common'
import { IssueDrawer } from './issue-detail'
import { age, displayLabel, getIssues, issuePath, projectPath } from './model'
import type { Filters, Issue } from './model'

type Mode = 'all' | 'assigned' | 'qa'
const settings: Record<Mode, { title: string; description: string; empty: string }> = {
  all: { title: 'All issues', description: 'Search, filter and review issues for this project.', empty: 'No matching issues' },
  assigned: { title: 'My assignments', description: 'Review issues assigned to you across all workflow stages.', empty: 'No matching assignments' },
  qa: { title: 'QA queue', description: 'Open a review to see the fix details, instructions and current attempt.', empty: 'The QA queue is empty' },
}
const preferenceKey = 'bugnova.issue-columns'
function getVisibility(): VisibilityState {
  try {
    return JSON.parse(localStorage.getItem(preferenceKey) ?? '{}')
  } catch {
    return {}
  }
}

function IssueIndex({ mode }: { mode: Mode }) {
  const project = useProject()
  const { user } = useAuth()
  const [filters, setFilters] = useState<Filters>({})
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<Issue | null>(null)
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>(getVisibility)
  const search = useDebounced(filters.search ?? '')
  const criteria: Filters = {
    ...filters,
    search,
    ...(mode === 'qa' ? { status: 'READY_FOR_QA' } : {}),
    ...(mode === 'assigned' && user ? { assignee_id: String(user.id) } : {}),
  }
  const query = useQuery({
    queryKey: ['project', project.id, 'bugs', criteria, page],
    queryFn: ({ signal }) => getIssues(project.id, criteria, page, signal),
    enabled: mode !== 'assigned' || Boolean(user),
    placeholderData: keepPreviousData,
  })
  const change = (field: keyof Filters, value: string) => {
    setFilters((old) => ({ ...old, [field]: value }))
    setPage(1)
  }
  const columns = useMemo<ColumnDef<Issue>[]>(() => [
    { id: 'identifier', header: 'Issue', enableHiding: false, cell: ({ row }) => <Link className="mono issue-identifier" to={issuePath(project.id, row.original.id)}>{project.key}-{row.original.id}</Link> },
    { accessorKey: 'title', header: 'Title', enableHiding: false, cell: ({ row }) => <Link className="issue-table-title" to={issuePath(project.id, row.original.id)}>{row.original.title}</Link> },
    { accessorKey: 'status', header: 'Status', cell: ({ row }) => <StatusBadge status={row.original.status} /> },
    { accessorKey: 'severity', header: 'Severity', cell: ({ row }) => <SeverityMark value={row.original.severity} /> },
    { accessorKey: 'priority', header: 'Priority', cell: ({ row }) => <span className="issue-priority">{row.original.priority ? displayLabel(row.original.priority) : '—'}</span> },
    { accessorKey: 'assignee_username', header: 'Assignee', cell: ({ row }) => row.original.assignee_username ?
      <span className="issue-assignee"><span className="avatar" aria-hidden="true">{row.original.assignee_username.slice(0, 2).toUpperCase()}</span>{row.original.assignee_username}</span> : <span className="muted">Unassigned</span> },
    ...(mode === 'qa' ? [{ accessorKey: 'fix_attempt', header: 'Attempt', cell: ({ row }) => <span className="mono">#{row.original.fix_attempt}</span> } satisfies ColumnDef<Issue>] : []),
    { accessorKey: 'created_at', header: 'Created', cell: ({ row }) => <time className="muted" dateTime={row.original.created_at} title={new Date(row.original.created_at).toLocaleString()}>{age(row.original.created_at)}</time> },
    {
      id: 'quick-view', header: '', enableHiding: false, cell: ({ row }) => mode === 'qa'
        ? <Button size="sm" variant="outline" onClick={() => setSelected(row.original)}>Review</Button>
        : <Button size="icon" variant="ghost" aria-label={`Preview ${project.key}-${row.original.id}`} onClick={() => setSelected(row.original)}><PanelRightOpen size={16} /></Button>,
    },
  ], [mode, project.id, project.key])
  // The server supplies a page of filtered rows. TanStack handles presentation and column visibility.
  const table = useReactTable({
    columns,
    data: query.data?.results ?? noRows,
    getCoreRowModel: getCoreRowModel(),
    manualFiltering: true,
    manualPagination: true,
    state: { columnVisibility },
    onColumnVisibilityChange: (update) => setColumnVisibility((previous) => {
      const next = typeof update === 'function' ? update(previous) : update
      try { localStorage.setItem(preferenceKey, JSON.stringify(next)) } catch { /* preferences are optional */ }
      return next
    }),
    getRowId: (row) => String(row.id),
  })
  const eligible = mode !== 'assigned' || Boolean(user)
  const meta = settings[mode]
  return (
    <div className="stack issue-index">
      <PageHeader title={meta.title} description={meta.description}>
        <Button asChild><Link to={`${projectPath(project.id)}/issues/new`}><Plus size={16} /> Report issue</Link></Button>
      </PageHeader>
      <section className="panel issue-table-panel">
        <div className="issue-list-toolbar">
          <IssueFilters value={filters} onChange={change} onClear={() => { setPage(1); setFilters({}) }} hideAssignee={mode === 'assigned'} hideStatus={mode === 'qa'} />
          <details className="issue-columns">
            <summary><Columns3 size={16} /> Columns</summary>
            <div className="panel">
              {table.getAllLeafColumns().filter((column) => column.getCanHide()).map((column) => (
                <label key={column.id}><input type="checkbox" checked={column.getIsVisible()} onChange={column.getToggleVisibilityHandler()} />{String(column.columnDef.header)}</label>
              ))}
            </div>
          </details>
        </div>
        {query.isPending && eligible && <div className="issue-list-skeleton" role="status" aria-label="Loading issues">
          {Array.from({ length: 5 }, (_, index) => <div className="issue-skeleton-row" key={index}><span /><span /><span /><span /></div>)}
        </div>}
        {query.isError && <div className="issue-list-error"><Notice tone="error">{apiError(query.error).message}</Notice>
          <Button size="sm" variant="outline" onClick={() => void query.refetch()}>Retry</Button></div>}
        {query.data && table.getRowModel().rows.length ? (
          <div className="issue-table-scroll" aria-busy={query.isFetching}>
            <table className="data-table issue-table">
              <thead>{table.getHeaderGroups().map((group) => <tr key={group.id}>
                {group.headers.map((header) => <th key={header.id} scope="col">{header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}</th>)}
              </tr>)}</thead>
              <tbody>{table.getRowModel().rows.map((row) => <tr key={row.id}>
                {row.getVisibleCells().map((cell) => <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}
              </tr>)}</tbody>
            </table>
          </div>
        ) : query.data && <EmptyState title={meta.empty} description={Object.values(filters).some(Boolean) ? 'Use a different search or clear a filter.' : undefined} />}
        {query.data && <IssuePagination page={query.data.page} count={query.data.count} pageSize={query.data.page_size} totalPages={query.data.total_pages} onPage={setPage} />}
      </section>
      <IssueDrawer issue={selected} onClose={() => setSelected(null)} />
    </div>
  )
}

const noRows: Issue[] = []
export function IssuesPage() {
  const { id } = useProject()
  return <IssueIndex key={id} mode="all" />
}

export function AssignmentsPage() {
  const { id } = useProject()
  return <IssueIndex key={id} mode="assigned" />
}

export function QAQueuePage() {
  const { id } = useProject()
  return <IssueIndex key={id} mode="qa" />
}
