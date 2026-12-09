import { formatDistanceToNowStrict, isValid, parseISO } from 'date-fns'
import { api } from '@/api/client'
import type { components } from '@/api/schema'

export type BugStatus = components['schemas']['BugStatus']
export type Issue = components['schemas']['BugListItem']
export type IssuePage = components['schemas']['BugPage']
export type IssueDetail = components['schemas']['BugDetail']
export type IssueCommentList = components['schemas']['BugCommentList']
export type EventPage = components['schemas']['ProjectEventPage']
export type ReleasePage = components['schemas']['ReleasePage']
export type ReleaseInfo = components['schemas']['ReleaseDetail']
export type Member = components['schemas']['ProjectMembership']

export const statuses = ['NEW', 'TRIAGED', 'IN_PROGRESS', 'READY_FOR_QA', 'CLOSED'] as const
export const severities = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'] as const
export const priorities = ['URGENT', 'HIGH', 'NORMAL', 'LOW'] as const

export const statusLabel: Record<BugStatus, string> = {
  NEW: 'New',
  TRIAGED: 'Triaged',
  IN_PROGRESS: 'In progress',
  READY_FOR_QA: 'Ready for QA',
  CLOSED: 'Closed',
}

export type Filters = {
  search?: string
  status?: string
  severity?: string
  priority?: string
  assignee_id?: string
  target_release_id?: string
}

export const projectPath = (projectId: number) => `/projects/${projectId}`
export const issuePath = (projectId: number, issueId: number) => `${projectPath(projectId)}/issues/${issueId}`
export const bugEndpoint = (projectId: number, issueId: number) => `${projectPath(projectId)}/bugs/${issueId}/`

export async function getIssues(projectId: number, filters: Filters, page: number, signal?: AbortSignal) {
  const { data } = await api.get<IssuePage>(`${projectPath(projectId)}/bugs/`, {
    params: { ...filters, page },
    signal,
  })
  return data
}

export async function getMembers(projectId: number, signal?: AbortSignal) {
  const { data } = await api.get<{ members: Member[] }>(`${projectPath(projectId)}/members/`, { signal })
  return data.members
}

export async function getReleases(projectId: number, page: number, plannedOnly: boolean, signal?: AbortSignal) {
  const { data } = await api.get<ReleasePage>(`${projectPath(projectId)}/releases/`, {
    params: { page, ...(plannedOnly ? { status: 'PLANNED' } : {}) }, signal,
  })
  return data
}

export const displayLabel = (value: string) => value.toLowerCase().replaceAll('_', ' ')
export function age(value: string) {
  const date = parseISO(value)
  return isValid(date) ? formatDistanceToNowStrict(date, { addSuffix: true }) : value
}
