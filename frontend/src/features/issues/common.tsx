import { useEffect, useState } from 'react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Search, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useProject } from '@/layouts/project-context'
import { displayLabel, getMembers, getReleases, priorities, severities, statuses, statusLabel } from './model'
import type { Filters } from './model'

export function useDebounced(value: string, delay = 300) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return debounced
}

export function useMembers(projectId: number, enabled = true) {
  return useQuery({
    queryKey: ['project', projectId, 'members', true],
    queryFn: ({ signal }) => getMembers(projectId, signal),
    enabled,
  })
}

export function useReleaseOptions(projectId: number, plannedOnly = false, enabled = true) {
  return useInfiniteQuery({
    queryKey: ['project', projectId, 'release-options', plannedOnly],
    queryFn: ({ pageParam, signal }) => getReleases(projectId, pageParam, plannedOnly, signal),
    initialPageParam: 1,
    getNextPageParam: (page) => page.page < page.total_pages ? page.page + 1 : undefined,
    enabled,
  })
}

export function IssueFilters({
  value, onChange, onClear, hideStatus, hideAssignee, compact = false,
}: {
  value: Filters
  onChange: (filter: keyof Filters, value: string) => void
  onClear: () => void
  hideStatus?: boolean
  hideAssignee?: boolean
  compact?: boolean
}) {
  const project = useProject()
  const members = useMembers(project.id, !hideAssignee)
  const releases = useReleaseOptions(project.id, false, !compact)
  const knownReleases = releases.data?.pages.flatMap((page) => page.results) ?? []
  return (
    <div className="issue-filters" aria-label="Issue filters">
      <label className="issue-search">
        <Search size={16} aria-hidden="true" />
        <input
          className="input"
          type="search"
          aria-label="Search issues"
          placeholder="Search issues..."
          value={value.search ?? ''}
          onChange={(event) => onChange('search', event.target.value)}
        />
      </label>
      <div className="issue-filter-selects">
        <SlidersHorizontal size={15} aria-hidden="true" className="muted" />
        {!hideStatus && <select className="select" aria-label="Filter by status" value={value.status ?? ''} onChange={(event) => onChange('status', event.target.value)}>
          <option value="">All statuses</option>
          {statuses.map((status) => <option key={status} value={status}>{statusLabel[status]}</option>)}
        </select>}
        <select className="select" aria-label="Filter by severity" value={value.severity ?? ''} onChange={(event) => onChange('severity', event.target.value)}>
          <option value="">All severities</option>
          {severities.map((severity) => <option key={severity} value={severity}>{displayLabel(severity)}</option>)}
        </select>
        {!compact && <select className="select" aria-label="Filter by priority" value={value.priority ?? ''} onChange={(event) => onChange('priority', event.target.value)}>
          <option value="">All priorities</option>
          {priorities.map((priority) => <option key={priority} value={priority}>{displayLabel(priority)}</option>)}
        </select>}
        {!hideAssignee && <select className="select" aria-label="Filter by assignee" value={value.assignee_id ?? ''} onChange={(event) => onChange('assignee_id', event.target.value)}>
          <option value="">All assignees</option>
          {members.data?.map((member) => <option key={member.user_id} value={member.user_id}>{member.username}</option>)}
        </select>}
        {!compact && <select className="select" aria-label="Filter by release" value={value.target_release_id ?? ''} onChange={(event) => onChange('target_release_id', event.target.value)}>
          <option value="">All releases</option>
          {knownReleases.map((release) => <option key={release.id} value={release.id}>v{release.version}</option>)}
        </select>}
        {!compact && releases.hasNextPage && <Button size="sm" variant="ghost" disabled={releases.isFetchingNextPage} onClick={() => void releases.fetchNextPage()}>More releases</Button>}
        {Object.values(value).some(Boolean) && <Button variant="ghost" size="sm" onClick={onClear}>Clear filters</Button>}
      </div>
    </div>
  )
}

export function SeverityMark({ value }: { value: string | null }) {
  if (!value) return <span className="muted">Untriaged</span>
  return <span className={`issue-severity severity-${value.toLowerCase()}`}><span aria-hidden="true" />{displayLabel(value)}</span>
}

export function IssuePagination({ page, count, pageSize, totalPages, onPage }: {
  page: number
  count: number
  pageSize: number
  totalPages: number
  onPage: (page: number) => void
}) {
  return (
    <div className="issue-pagination">
      <span className="muted">{count ? `${(page - 1) * pageSize + 1}–${Math.min(page * pageSize, count)} of ${count}` : '0'} issues</span>
      <div className="actions">
        <Button variant="outline" size="sm" onClick={() => onPage(page - 1)} disabled={page <= 1}>Previous</Button>
        <span className="mono">Page {page} of {totalPages}</span>
        <Button variant="outline" size="sm" onClick={() => onPage(page + 1)} disabled={page >= totalPages}>Next</Button>
      </div>
    </div>
  )
}
