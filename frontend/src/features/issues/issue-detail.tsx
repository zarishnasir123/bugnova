import { useState } from 'react'
import type { FormEvent } from 'react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Clipboard, GitBranch, Link2, MessageCircle, RefreshCw, Workflow } from 'lucide-react'
import { Link, useHref, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { api, apiError } from '@/api/client'
import { EmptyState, Notice, Spinner, StatusBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useAuth } from '@/features/auth/auth'
import { useProject } from '@/layouts/project-context'
import { SeverityMark, useMembers, useReleaseOptions } from './common'
import { age, bugEndpoint, displayLabel, issuePath, priorities, projectPath, severities } from './model'
import type { EventPage, IssueCommentList, IssueDetail, ReleaseInfo } from './model'

export type WorkflowKind = 'triage' | 'assignment' | 'start' | 'submit-fix' | 'verify-pass' | 'verify-fail' | 'reopen' | 'target-release'

const actionLabel: Record<WorkflowKind, string> = {
  triage: 'Triage issue',
  assignment: 'Reassign developer',
  start: 'Start work',
  'submit-fix': 'Submit fix',
  'verify-pass': 'Pass QA',
  'verify-fail': 'Fail QA',
  reopen: 'Reopen issue',
  'target-release': 'Change target release',
}

type WorkflowSelection = { kind: WorkflowKind; attempt: number }
type WorkflowFields = { reason: string; notes: string; assignee: string; severity: string; priority: string; summary: string; instructions: string; release: string }

async function runWorkflow(projectId: number, bugId: number, selection: WorkflowSelection, form: WorkflowFields) {
  const path = bugEndpoint(projectId, bugId)
  const reason = form.reason.trim()
  switch (selection.kind) {
    case 'triage':
      return api.post(`${path}triage/`, { assignee_id: Number(form.assignee), severity: form.severity, priority: form.priority })
    case 'assignment':
      return api.patch(`${path}assignment/`, { assignee_id: Number(form.assignee), reason })
    case 'start':
      return api.post(`${path}start/`)
    case 'submit-fix':
      return api.post(`${path}submit-fix/`, { fix_summary: form.summary.trim(), verification_instructions: form.instructions.trim() })
    case 'verify-pass':
    case 'verify-fail':
      return api.post(`${path}verify/`, {
        result: selection.kind === 'verify-pass' ? 'PASS' : 'FAIL',
        fix_attempt: selection.attempt,
        notes: form.notes.trim(),
      })
    case 'reopen':
      return api.post(`${path}reopen/`, { reason, ...(form.assignee ? { assignee_id: Number(form.assignee) } : {}) })
    case 'target-release':
      return api.patch(`${path}target-release/`, { target_release_id: form.release ? Number(form.release) : null, reason })
  }
}

function WorkflowForm({ bug, selection, finish }: { bug: IssueDetail; selection: WorkflowSelection; finish: () => void }) {
  const project = useProject()
  const cache = useQueryClient()
  const kind = selection.kind
  const [fields, setFields] = useState<WorkflowFields>({
    reason: '', notes: '', assignee: '', severity: bug.severity ?? 'MEDIUM', priority: bug.priority ?? 'NORMAL',
    summary: '', instructions: '', release: String(bug.target_release_id ?? ''),
  })
  const change = (name: keyof WorkflowFields, value: string) => setFields((prev) => ({ ...prev, [name]: value }))
  const allowsAssignee = kind === 'triage' || kind === 'assignment' || (kind === 'reopen' && project.role === 'LEAD')
  const members = useMembers(project.id, allowsAssignee || kind === 'reopen')
  const releases = useReleaseOptions(project.id, true, kind === 'target-release')
  const developers = (members.data ?? []).filter((member) => member.role === 'DEVELOPER')
  const needsAssignee = kind === 'triage' || kind === 'assignment' || (kind === 'reopen' && !developers.some((member) => member.user_id === bug.assignee_id))
  const eligibleDevelopers = kind === 'assignment' ? developers.filter((member) => member.user_id !== bug.assignee_id) : developers
  const releaseOptions = releases.data?.pages.flatMap((page) => page.results) ?? []
  const verifies = kind === 'verify-pass' || kind === 'verify-fail'
  const staleAttempt = verifies && selection.attempt !== bug.fix_attempt
  const mutation = useMutation({
    mutationFn: () => runWorkflow(project.id, bug.id, selection, fields),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: ['project', project.id] })
      toast.success({
        triage: 'Issue triaged', assignment: 'Developer reassigned', start: 'Work started',
        'submit-fix': 'Fix submitted', 'verify-pass': 'QA passed', 'verify-fail': 'QA failed',
        reopen: 'Issue reopened', 'target-release': 'Release scope updated',
      }[kind])
      finish()
    },
    onError: (error) => {
      if (apiError(error).status === 409) {
        void cache.invalidateQueries({ queryKey: ['project', project.id, 'issue', bug.id] })
      }
    },
  })
  const cannotReopen = kind === 'reopen' && project.role === 'QA' && needsAssignee && members.isSuccess
  const choicesUnavailable =
    ((allowsAssignee || kind === 'reopen') && (members.isPending || members.isError)) ||
    (kind === 'target-release' && (releases.isPending || releases.isError))
  const invalid =
    (allowsAssignee && needsAssignee && !fields.assignee) ||
    (verifies && !fields.notes.trim()) ||
    (kind === 'submit-fix' && (!fields.summary.trim() || !fields.instructions.trim())) ||
    ((kind === 'reopen' || kind === 'target-release') && !fields.reason.trim())
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!invalid && !staleAttempt && !choicesUnavailable && !cannotReopen && !mutation.isPending) mutation.mutate()
  }
  return (
    <form className="form-grid issue-workflow-form" onSubmit={submit}>
      {verifies && <p className="muted">Record a {kind === 'verify-pass' ? 'pass' : 'failure'} for fix attempt <strong className="mono">#{selection.attempt}</strong>.</p>}
      {kind === 'start' && <p className="muted">Move this issue from Triaged to In progress.</p>}
      {staleAttempt && <Notice tone="error">A newer fix attempt is available. Close this dialog and review the latest fix.</Notice>}
      {cannotReopen && <Notice tone="error">A lead must assign an active developer before this issue can reopen.</Notice>}
      {members.isError && (allowsAssignee || kind === 'reopen') && <Notice tone="error">{apiError(members.error).message}</Notice>}
      {kind === 'target-release' && releases.isError && <Notice tone="error">{apiError(releases.error).message}</Notice>}
      {mutation.isError && <Notice tone="error">{apiError(mutation.error).message}</Notice>}
      {allowsAssignee && (
        <label className="field"><span>Developer</span>
          <select className="select" value={fields.assignee} onChange={(event) => change('assignee', event.target.value)} required={needsAssignee}>
            <option value="">{members.isPending ? 'Loading developers…' : !needsAssignee ? 'Keep current developer' : 'Select an active developer'}</option>
            {eligibleDevelopers.map((member) => <option key={member.user_id} value={member.user_id}>{member.username}</option>)}
          </select>
        </label>
      )}
      {kind === 'triage' && <div className="issue-form-pair">
        <label className="field"><span>Severity</span>
          <select className="select" value={fields.severity} onChange={(event) => change('severity', event.target.value)}>
            {severities.map((item) => <option key={item} value={item}>{displayLabel(item)}</option>)}
          </select>
        </label>
        <label className="field"><span>Priority</span>
          <select className="select" value={fields.priority} onChange={(event) => change('priority', event.target.value)}>
            {priorities.map((item) => <option key={item} value={item}>{displayLabel(item)}</option>)}
          </select>
        </label>
      </div>}
      {kind === 'target-release' && <label className="field"><span>Target release</span>
        <select className="select" value={fields.release} onChange={(event) => change('release', event.target.value)}>
          <option value="">Backlog — no release</option>
          {bug.target_release_id && !releaseOptions.some((option) => option.id === bug.target_release_id) &&
            <option value={bug.target_release_id}>Current release #{bug.target_release_id}</option>}
          {releaseOptions.map((option) => <option key={option.id} value={option.id}>v{option.version}</option>)}
        </select>
        {releases.hasNextPage && <Button type="button" variant="ghost" size="sm" onClick={() => void releases.fetchNextPage()}>More planned releases</Button>}
      </label>}
      {kind === 'submit-fix' && <>
        <label className="field"><span>Fix summary</span><textarea className="textarea" maxLength={10_000} rows={3} required value={fields.summary} onChange={(event) => change('summary', event.target.value)} /></label>
        <label className="field"><span>Verification instructions</span><textarea className="textarea" maxLength={10_000} rows={3} required value={fields.instructions} onChange={(event) => change('instructions', event.target.value)} /></label>
      </>}
      {verifies && <label className="field"><span>Verification notes</span><textarea className="textarea" maxLength={10_000} rows={4} required value={fields.notes} onChange={(event) => change('notes', event.target.value)} /></label>}
      {['assignment', 'reopen', 'target-release'].includes(kind) &&
        <label className="field"><span>Reason {kind === 'assignment' && <span className="muted">(optional)</span>}</span><textarea className="textarea" maxLength={10_000} rows={3} required={kind !== 'assignment'} value={fields.reason} onChange={(event) => change('reason', event.target.value)} /></label>}
      <div className="actions issue-action-footer">
        <Button type="button" variant="outline" onClick={finish} disabled={mutation.isPending}>Cancel</Button>
        <Button type="submit" variant={kind === 'verify-fail' ? 'destructive' : 'default'} disabled={invalid || staleAttempt || cannotReopen || choicesUnavailable || mutation.isPending}>
          {mutation.isPending ? 'Saving…' : actionLabel[kind]}
        </Button>
      </div>
    </form>
  )
}

function IssueDiscussion({ bug }: { bug: IssueDetail }) {
  const project = useProject()
  const { user } = useAuth()
  const cache = useQueryClient()
  const [body, setBody] = useState('')
  const endpoint = `${bugEndpoint(project.id, bug.id)}comments/`
  const key = ['project', project.id, 'issue', bug.id, 'comments']
  const comments = useQuery({
    queryKey: key,
    queryFn: async ({ signal }) => (await api.get<IssueCommentList>(endpoint, { signal })).data,
  })
  const members = useMembers(project.id)
  const comment = useMutation({
    mutationFn: () => api.post(endpoint, { body: body.trim() }),
    onSuccess: () => {
      setBody('')
      void cache.invalidateQueries({ queryKey: key })
      toast.success('Comment posted')
    },
  })
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (body.trim() && !comment.isPending) comment.mutate()
  }
  return (
    <section className="panel issue-content-panel">
      <h2><MessageCircle size={16} /> Discussion</h2>
      {comments.isPending && <Spinner />}
      {comments.isError && <Notice tone="error">{apiError(comments.error).message}</Notice>}
      {comments.isSuccess && comments.data.comments.length === 0 && <p className="muted">No comments yet.</p>}
      {comments.data?.comments.map((item) => {
        const author = members.data?.find((member) => member.user_id === item.author_id)?.username ??
          (user?.id === item.author_id ? user.username : `Member #${item.author_id}`)
        return <article className="issue-comment" key={item.id}>
          <span className="avatar" aria-hidden="true">{author.slice(0, 2).toUpperCase()}</span>
          <div><div className="issue-comment-byline"><strong>{author}</strong><time dateTime={item.created_at} title={new Date(item.created_at).toLocaleString()}>{age(item.created_at)}</time></div>
            <p>{item.body}</p></div>
        </article>
      })}
      <form className="issue-comment-form" onSubmit={submit}>
        {comment.isError && <Notice tone="error">{apiError(comment.error).message}</Notice>}
        <label className="field"><span>Add a comment</span><textarea className="textarea" rows={3} maxLength={10_000} required value={body} onChange={(event) => setBody(event.target.value)} /></label>
        <div className="actions"><Button type="submit" size="sm" disabled={!body.trim() || comment.isPending}>{comment.isPending ? 'Posting…' : 'Post comment'}</Button></div>
      </form>
    </section>
  )
}

function IssueActivity({ bugId }: { bugId: number }) {
  const project = useProject()
  const query = useInfiniteQuery({
    queryKey: ['project', project.id, 'events', 'issue-history'],
    queryFn: async ({ pageParam, signal }) => (await api.get<EventPage>(`${projectPath(project.id)}/events/`, { params: { page: pageParam }, signal })).data,
    initialPageParam: 1,
    getNextPageParam: (page) => page.page < page.total_pages ? page.page + 1 : undefined,
  })
  const events = query.data?.pages.flatMap((page) => page.results).filter((event) => event.bug_id === bugId) ?? []
  return (
    <section className="panel issue-content-panel">
      <h2><Workflow size={16} /> Activity</h2>
      {query.isPending && <Spinner />}
      {query.isError && <Notice tone="error">{apiError(query.error).message}</Notice>}
      {query.isSuccess && !events.length && <p className="muted">{query.hasNextPage ? 'No activity for this issue on the loaded project pages.' : 'No activity recorded for this issue.'}</p>}
      {!!events.length && <ol className="issue-timeline">{events.map((event) => (
        <li key={event.id}><span /><div><strong>{event.actor_username}</strong> <span className="issue-event-action">{displayLabel(event.action)}</span>
          <time dateTime={event.created_at} title={new Date(event.created_at).toLocaleString()}>{age(event.created_at)}</time></div></li>
      ))}</ol>}
      {query.hasNextPage && <Button type="button" size="sm" variant="outline" onClick={() => void query.fetchNextPage()} disabled={query.isFetchingNextPage}>{query.isFetchingNextPage ? 'Loading…' : 'Load earlier events'}</Button>}
    </section>
  )
}

function IssueContent({ bug, initialAction, inDrawer, refresh, refreshing }: { bug: IssueDetail; initialAction?: WorkflowKind; inDrawer: boolean; refresh: () => void; refreshing: boolean }) {
  const project = useProject()
  const { user } = useAuth()
  const issueHref = useHref(issuePath(project.id, bug.id))
  const [selected, setSelected] = useState<WorkflowSelection | null>(initialAction ? { kind: initialAction, attempt: bug.fix_attempt } : null)
  const targetRelease = useQuery({
    queryKey: ['project', project.id, 'release', bug.target_release_id],
    queryFn: async ({ signal }) => (await api.get<ReleaseInfo>(`${projectPath(project.id)}/releases/${bug.target_release_id}/`, { signal })).data,
    enabled: Boolean(bug.target_release_id),
  })
  const isReleased = targetRelease.data?.status === 'RELEASED'
  const canChange = !bug.target_release_id || targetRelease.data?.status === 'PLANNED'
  const isAssignedDeveloper = project.role === 'DEVELOPER' && user?.id === bug.assignee_id
  const options: WorkflowKind[] = []
  if (canChange) {
    if (project.role === 'LEAD') {
      if (bug.status === 'NEW') options.push('triage')
      if (bug.status === 'TRIAGED' || bug.status === 'IN_PROGRESS') options.push('assignment')
    }
    if (isAssignedDeveloper && bug.status === 'TRIAGED') options.push('start')
    if (isAssignedDeveloper && bug.status === 'IN_PROGRESS') options.push('submit-fix')
    if (project.role === 'QA' && bug.status === 'READY_FOR_QA' && user?.id !== bug.fix_submitted_by) options.push('verify-pass', 'verify-fail')
    if ((project.role === 'LEAD' || project.role === 'QA') && bug.status === 'CLOSED') options.push('reopen')
    if (project.role === 'LEAD') options.push('target-release')
  }
  const identifier = `${project.key}-${bug.id}`
  async function copy(value: string, label: string) {
    try {
      await navigator.clipboard.writeText(value)
      toast.success(`${label} copied`)
    } catch {
      toast.error(`Could not copy ${label.toLowerCase()}`)
    }
  }
  const action = selected && options.includes(selected.kind) ? selected : null
  const showRequestedIssue = Boolean(selected && !action && (!bug.target_release_id || targetRelease.isSuccess || targetRelease.isError))
  const [showActivity, setShowActivity] = useState(false)
  return (
    <div className={`stack issue-detail-body${inDrawer ? ' is-drawer' : ''}`}>
      <div className="issue-detail-heading">
        <div className="issue-identifiers">
          <span className="mono issue-identifier">{identifier}</span>
          <StatusBadge status={bug.status} />
          {isReleased && <span className="issue-frozen">Released</span>}
        </div>
        {inDrawer ? <h2>{bug.title}</h2> : <h1>{bug.title}</h1>}
        <div className="actions issue-detail-tools">
          <Button variant="ghost" size="sm" aria-label="Refresh issue" disabled={refreshing} onClick={refresh}><RefreshCw size={15} /> {refreshing ? "Refreshing..." : "Refresh issue"}</Button>
          <Button variant="ghost" size="sm" onClick={() => void copy(identifier, 'Issue ID')}><Clipboard size={15} /> Copy ID</Button>
          <Button variant="ghost" size="sm" onClick={() => void copy(new URL(issueHref, window.location.origin).href, 'Link')}><Link2 size={15} /> Copy link</Button>
          {inDrawer && <Button variant="outline" size="sm" asChild><Link to={issuePath(project.id, bug.id)}>Open full issue</Link></Button>}
        </div>
      </div>
      {targetRelease.isError && bug.target_release_id !== null && <Notice tone="error">The target release could not be checked. Refresh to load workflow actions.</Notice>}
      {showRequestedIssue && (
        <div className="actions issue-workflow-unavailable"><Notice tone="error">That transition is unavailable for the current issue or project role.</Notice><Button size="sm" variant="ghost" onClick={() => setSelected(null)}>Dismiss</Button></div>
      )}
      {options.length > 0 && <div className="actions issue-workflow-actions">
        {options.map((kind) => <Button key={kind} size="sm" variant={['start', 'submit-fix', 'verify-pass', 'triage'].includes(kind) ? 'default' : 'outline'} onClick={() => setSelected({ kind, attempt: bug.fix_attempt })}>{actionLabel[kind]}</Button>)}
      </div>}
      <div className="issue-detail-grid">
        <div className="stack issue-detail-main">
          <section className="panel issue-content-panel issue-report">
            <h2>Description</h2><p>{bug.description}</p>
            <h3>Steps to reproduce</h3><p>{bug.steps_to_reproduce}</p>
            <div className="issue-form-pair issue-result-pair">
              <div><h3>Expected result</h3><p>{bug.expected_result}</p></div>
              <div><h3>Actual result</h3><p>{bug.actual_result}</p></div>
            </div>
          </section>
          {bug.fix_attempt > 0 && <section className="panel issue-content-panel">
            <h2><GitBranch size={16} /> Fix attempt <span className="mono">#{bug.fix_attempt}</span></h2>
            <h3>Fix summary</h3><p>{bug.fix_summary}</p>
            <h3>Verification instructions</h3><p>{bug.verification_instructions}</p>
            {bug.fix_submitted_at && <p className="muted"><time dateTime={bug.fix_submitted_at} title={new Date(bug.fix_submitted_at).toLocaleString()}>Submitted {age(bug.fix_submitted_at)}</time></p>}
            {bug.verified_at && <>
              <h3>QA verification · Attempt {bug.verified_attempt}</h3>
              <p>{bug.verification_notes}</p>
              <p className="muted">Passed <time dateTime={bug.verified_at} title={new Date(bug.verified_at).toLocaleString()}>{age(bug.verified_at)}</time></p>
            </>}
          </section>}
          <IssueDiscussion bug={bug} />
          {showActivity ? <IssueActivity bugId={bug.id} /> :
            <Button size="sm" variant="outline" className="issue-activity-trigger" onClick={() => setShowActivity(true)}><Workflow size={16} /> Show issue activity</Button>}
        </div>
        <aside className="panel issue-content-panel issue-property-panel">
          <h2>Properties</h2>
          <dl className="issue-properties">
            <div><dt>Severity</dt><dd><SeverityMark value={bug.severity} /></dd></div>
            <div><dt>Priority</dt><dd>{bug.priority ? displayLabel(bug.priority) : 'Untriaged'}</dd></div>
            <div><dt>Assignee</dt><dd>{bug.assignee_username ?? 'Unassigned'}</dd></div>
            <div><dt>Reporter</dt><dd>{bug.reporter_username}</dd></div>
            <div><dt>Target release</dt><dd>{bug.target_release_id ? <Link to={`${projectPath(project.id)}/releases/${bug.target_release_id}`}>{targetRelease.data ? `v${targetRelease.data.version}` : `#${bug.target_release_id}`}</Link> : 'Backlog'}</dd></div>
            <div><dt>Created</dt><dd><time dateTime={bug.created_at} title={new Date(bug.created_at).toLocaleString()}>{age(bug.created_at)}</time></dd></div>
            <div><dt>Updated</dt><dd><time dateTime={bug.updated_at} title={new Date(bug.updated_at).toLocaleString()}>{age(bug.updated_at)}</time></dd></div>
            {bug.regression_of_id && <div><dt>Regression of</dt><dd><Link to={issuePath(project.id, bug.regression_of_id)}>{project.key}-{bug.regression_of_id}</Link></dd></div>}
          </dl>
        </aside>
      </div>
      {action && <Dialog open onOpenChange={(open) => { if (!open) setSelected(null) }}>
        <DialogContent className="issue-workflow-dialog">
          <DialogHeader><DialogTitle>{actionLabel[action.kind]}</DialogTitle><DialogDescription>{identifier} · {bug.title}</DialogDescription></DialogHeader>
          <WorkflowForm key={action.kind} bug={bug} selection={action} finish={() => setSelected(null)} />
        </DialogContent>
      </Dialog>}
    </div>
  )
}

function IssueQuery({ bugId, initialAction, inDrawer = false }: { bugId: number; initialAction?: WorkflowKind; inDrawer?: boolean }) {
  const project = useProject()
  const query = useQuery({
    queryKey: ['project', project.id, 'issue', bugId],
    queryFn: async ({ signal }) => (await api.get<IssueDetail>(bugEndpoint(project.id, bugId), { signal })).data,
    enabled: Number.isSafeInteger(bugId) && bugId > 0,
  })
  if (!Number.isSafeInteger(bugId) || bugId <= 0) return <EmptyState title="Issue not found" description="This issue ID is invalid." />
  if (query.isPending) return <Spinner />
  if (query.isError && !query.data) {
    const problem = apiError(query.error)
    return <div className="stack"><EmptyState title={problem.status === 404 ? 'Issue unavailable' : 'Could not load this issue'} description={problem.message} />
      {problem.status !== 404 && <div className="actions"><Button size="sm" variant="outline" onClick={() => void query.refetch()}>Retry</Button></div>}</div>
  }
  return query.data ? <IssueContent key={query.data.id} bug={query.data} initialAction={initialAction} inDrawer={inDrawer} refresh={() => void query.refetch()} refreshing={query.isFetching} /> : null
}

export function IssueDrawer({ issue, onClose, action }: { issue: { id: number; title: string } | null; onClose: () => void; action?: WorkflowKind }) {
  return <Dialog open={Boolean(issue)} onOpenChange={(open) => { if (!open) onClose() }}>
    {issue && <DialogContent className="issue-drawer">
      <DialogHeader className="issue-drawer-header">
        <DialogTitle>Issue details</DialogTitle>
        <DialogDescription>{issue.title}</DialogDescription>
      </DialogHeader>
      <IssueQuery bugId={issue.id} initialAction={action} inDrawer />
    </DialogContent>}
  </Dialog>
}

export function IssueDetailPage() {
  const project = useProject()
  const { bugId } = useParams<{ bugId: string }>()
  return (
    <div className="stack">
      <div className="actions">
        <Button variant="ghost" size="sm" asChild><Link to={`${projectPath(project.id)}/issues`}><ArrowLeft size={16} /> All issues</Link></Button>
      </div>
      <IssueQuery bugId={Number(bugId)} />
    </div>
  )
}
