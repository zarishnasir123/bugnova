import { useQuery } from '@tanstack/react-query'
import { format, formatDistanceToNow, parseISO } from 'date-fns'
import { ArrowRight, CheckCircle2, CircleDot, ClipboardCheck, Layers3, RefreshCw } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, apiError } from '@/api/client'
import type { components } from '@/api/schema'
import { EmptyState, initials, Notice, PageHeader, StatusBadge, statusLabels } from '@/components/common'
import { Button } from '@/components/ui/button'
import { useProject } from '@/layouts/project-context'

type Schemas = components['schemas']
type TrendRow = Schemas['BugTrendDay']
type DistributionRow = { label: string; value: number; color: string }

const pollSeconds = Number(import.meta.env.VITE_ANALYTICS_POLL_SECONDS ?? 10)
const poll = {
  refetchInterval: Number.isFinite(pollSeconds) && pollSeconds >= 1 ? pollSeconds * 1000 : 10000,
  refetchIntervalInBackground: false,
}
const dayLabel = (value: string) => format(parseISO(value), 'MMM d')
const chartLabel = { fill: 'var(--muted)', fontSize: 11 }
const chartStyle = { background: 'var(--raised)', border: '1px solid var(--border-strong)', borderRadius: 7, color: 'var(--text)', fontSize: 11 }
const axisStyle = { stroke: 'var(--border)' }
const grid = { stroke: 'var(--border)', strokeDasharray: '3 4', vertical: false }
const statusColors = ['var(--muted)', 'var(--blue)', 'var(--accent)', 'var(--amber)', 'var(--green)']
const severityColors = ['var(--red)', 'var(--amber)', 'var(--blue)', 'var(--green)', 'var(--muted)']
const listColors = ['var(--accent)', 'var(--teal)', 'var(--amber)']

function read<T>(path: string, signal: AbortSignal, params?: Record<string, string | number>) {
  return api.get<T>(path, { signal, params }).then(response => response.data)
}

function Panel({ title, description, children, className = '' }: { title: string; description?: string; children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`} aria-label={title}>
    <div className="panel-header"><div><h2>{title}</h2>{description && <p>{description}</p>}</div></div>
    {children}
  </section>
}

function VolumeChart({ rows, keys }: { rows: TrendRow[]; keys: ('reported' | 'qa_passes' | 'reopened')[] }) {
  const labels = { reported: 'Reported', qa_passes: 'QA passes', reopened: 'Reopened' }
  return <div className="chart-container" role="img" aria-label={`Daily counts for ${keys.map(key => labels[key]).join(' and ')}`}>
    <ResponsiveContainer width="100%" height="100%" minWidth={0}>
      <BarChart data={rows} barCategoryGap="18%" margin={{ top: 8, right: 7, left: -14, bottom: 0 }} accessibilityLayer>
        <CartesianGrid {...grid} /><XAxis dataKey="date" tickFormatter={dayLabel} tick={chartLabel} axisLine={axisStyle} tickLine={false} minTickGap={24} />
        <YAxis tick={chartLabel} axisLine={false} tickLine={false} allowDecimals={false} />
        <Tooltip labelFormatter={label => typeof label === 'string' ? dayLabel(label) : label} contentStyle={chartStyle} cursor={{ fill: 'var(--hover)' }} />
        {keys.length > 1 && <Legend iconType="circle" iconSize={7} wrapperStyle={{ fontSize: 11 }} />}
        {keys.map((key, index) => <Bar key={key} dataKey={key} name={labels[key]} fill={listColors[index]} maxBarSize={22} radius={[3, 3, 0, 0]} isAnimationActive={false} />)}
      </BarChart>
    </ResponsiveContainer>
  </div>
}

function OpenChart({ rows }: { rows: TrendRow[] }) {
  return <div className="chart-container tall" role="img" aria-label="Historical daily closing balance of open bugs">
    <ResponsiveContainer width="100%" height="100%" minWidth={0}>
      <AreaChart data={rows} margin={{ top: 8, right: 9, left: -9, bottom: 0 }} accessibilityLayer>
        <CartesianGrid {...grid} /><XAxis dataKey="date" tickFormatter={dayLabel} tick={chartLabel} axisLine={axisStyle} tickLine={false} minTickGap={22} />
        <YAxis tick={chartLabel} axisLine={false} tickLine={false} allowDecimals={false} />
        <Tooltip labelFormatter={label => typeof label === 'string' ? dayLabel(label) : label} contentStyle={chartStyle} />
        <Area type="monotone" dataKey="open_bugs" name="Open bugs" stroke="var(--accent)" strokeWidth={2} fill="var(--accent)" fillOpacity={0.12} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  </div>
}

function Distribution({ rows }: { rows: DistributionRow[] }) {
  if (!rows.some(row => row.value)) return <EmptyState title="No bugs in this distribution" />
  return <div className="chart-pie-row">
    <div className="chart-pie" role="img" aria-label={rows.map(row => `${row.label} ${row.value}`).join(', ')}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <PieChart accessibilityLayer><Pie nameKey="label" dataKey="value" data={rows} innerRadius="54%" outerRadius="82%" paddingAngle={2} stroke="var(--panel)" isAnimationActive={false}>
          {rows.map(row => <Cell key={row.label} fill={row.color} />)}
        </Pie><Tooltip contentStyle={chartStyle} /></PieChart>
      </ResponsiveContainer>
    </div>
    <ul className="chart-legend">{rows.map(row => <li key={row.label}><i className="legend-dot" style={{ background: row.color }} /><span>{row.label}</span><strong>{row.value}</strong></li>)}</ul>
  </div>
}

function Dashboard({ full }: { full: boolean }) {
  const project = useProject()
  const path = `/projects/${project.id}`
  const [days, setDays] = useState(30)
  const stats = useQuery({ ...poll, queryKey: ['project', project.id, 'analytics', 'summary'], queryFn: ({ signal }) => read<Schemas['ProjectAnalyticsSummary']>(path + '/analytics/summary/', signal) })
  const trends = useQuery({ ...poll, queryKey: ['project', project.id, 'analytics', 'trends', days], queryFn: ({ signal }) => read<Schemas['ProjectBugTrends']>(path + '/analytics/trends/', signal, { days }) })
  const releases = useQuery({ ...poll, queryKey: ['project', project.id, 'analytics', 'releases'], queryFn: ({ signal }) => read<Schemas['ProjectReleaseStatistics']>(path + '/analytics/releases/', signal) })
  const activity = useQuery({ ...poll, enabled: !full, queryKey: ['project', project.id, 'events', 1], queryFn: ({ signal }) => read<Schemas['ProjectEventPage']>(path + '/events/', signal) })
  const planned = releases.data?.results.find(item => item.status === 'PLANNED')
  const blockers = useQuery({ ...poll, enabled: !full && Boolean(planned), queryKey: ['project', project.id, 'readiness', planned?.release_id], queryFn: ({ signal }) => read<Schemas['ReleaseReadiness']>(path + `/releases/${planned?.release_id}/readiness/`, signal) })
  const loaded = stats.data?.summary
  const metrics = [
    { label: 'Total issues', value: loaded?.total_bugs, icon: Layers3, tone: 'accent' },
    { label: 'Open issues', value: loaded?.open_bugs, icon: CircleDot, tone: 'blue' },
    { label: 'Awaiting QA', value: loaded?.awaiting_qa, icon: ClipboardCheck, tone: 'amber' },
    { label: 'Closed', value: loaded?.closed_bugs, icon: CheckCircle2, tone: 'green' },
  ]
  const queries = [stats, trends, releases, ...(full ? [] : [activity]), ...(!full && planned ? [blockers] : [])]
  const failed = queries.find(query => query.isError)
  const refreshing = queries.some(query => query.isFetching)
  const updated = Math.max(...queries.map(query => query.dataUpdatedAt))
  const rows = trends.data?.series ?? []
  const statuses = Object.entries(stats.data?.status_counts ?? {}).map(([key, value], i) => ({ label: statusLabels[key] ?? key, value, color: statusColors[i % 5] }))
  const severities = Object.entries(stats.data?.open_severity_counts ?? {}).map(([key, value], i) => ({ label: statusLabels[key] ?? key, value, color: severityColors[i % 5] }))
  return <>
    <PageHeader title={full ? 'Analytics' : 'Project overview'} description={full ? 'Historical activity, issue distribution, and release readiness.' : project.name}>
      <div className="segmented" aria-label="Analytics date range">{[7, 30, 90].map(value => <button key={value} type="button" aria-pressed={days === value} onClick={() => setDays(value)}>{value} days</button>)}</div>
      <Button variant="outline" size="icon" aria-label="Refresh analytics" disabled={refreshing} onClick={() => { for (const query of queries) void query.refetch() }}><RefreshCw size={15} /></Button>
    </PageHeader>
    {failed && <div className="analytics-error"><Notice tone="error">{failed.data ? 'Refresh failed. Showing the last successful data. ' : ''}{apiError(failed.error).message}</Notice></div>}
    <div className="dashboard-metrics">{metrics.map(({ label, value, icon: Icon, tone }) => <div className="panel metric" key={label}><div className="metric-top">{label}<span className="metric-icon" data-tone={tone}><Icon size={14} /></span></div><strong>{value ?? (stats.isPending ? 'Loading' : '—')}</strong></div>)}</div>
    <div className="chart-grid">
      <Panel title="Open issues over time" description={`${trends.data?.timezone ?? 'Asia/Karachi'} · Today is partial`}>
        {rows.length ? <OpenChart rows={rows} /> : trends.isPending ? <div className="chart-container skeleton" aria-label="Loading trend" /> : <EmptyState title="Trend unavailable" />}
      </Panel>
      <Panel title="Reports vs QA passes" description="Daily workflow activity">
        {rows.length ? <VolumeChart rows={rows} keys={['reported', 'qa_passes']} /> : trends.isPending ? <div className="chart-container skeleton" /> : <EmptyState title="Activity unavailable" />}
      </Panel>
    </div>
    {full && <div className="chart-grid analytics-daily">
      <Panel title="Daily reports">{rows.length ? <VolumeChart rows={rows} keys={['reported']} /> : <EmptyState title="Reports unavailable" />}</Panel>
      <Panel title="Daily QA passes">{rows.length ? <VolumeChart rows={rows} keys={['qa_passes']} /> : <EmptyState title="QA data unavailable" />}</Panel>
      <Panel title="Reopened issues" className="span-full">{rows.length ? <VolumeChart rows={rows} keys={['reopened']} /> : <EmptyState title="Reopen data unavailable" />}</Panel>
    </div>}
    <div className="chart-grid">
      <Panel title="Status distribution" description="All project issues">{stats.data ? <Distribution rows={statuses} /> : <div className="chart-pie skeleton" />}</Panel>
      <Panel title="Open issues by severity" description="Includes untriaged issues">{stats.data ? <Distribution rows={severities} /> : <div className="chart-pie skeleton" />}</Panel>
    </div>
    <div className="chart-grid">
      <Panel title="Release verification" description="Verified fixes in each version" className={full ? 'span-full' : ''}>
        {releases.data?.results.length ? <div className="bar-list">
          {(full ? releases.data.results : releases.data.results.slice(0, 4)).map(item => <Link key={item.release_id} className="bar-row" to={path + `/releases/${item.release_id}`}>
            <div><span className="mono">v{item.version}</span><StatusBadge status={item.readiness} /><span>{item.verified_bugs}/{item.total_bugs} · {item.progress_percentage}%</span></div>
            <span className="bar-track"><span className="bar-fill" style={{ width: `${item.progress_percentage}%` }} /></span>
          </Link>)}
          {!full && blockers.data?.blockers.length ? <Notice>{blockers.data.blockers[0].message} <Link className="link" to={path + `/releases/${planned?.release_id}`}>View blockers</Link></Notice> : null}
        </div> : releases.isPending ? <div className="skeleton" /> : <EmptyState title={releases.isError ? 'Release progress unavailable' : 'No releases yet'} />}
      </Panel>
      {!full && <Panel title="Recent activity" description="Latest updates in this project">
        {activity.data?.results.length ? <>
          <ul className="activity-list">{activity.data.results.slice(0, 5).map(event => <li key={event.id}>
            <span className="avatar">{initials(event.actor_username)}</span><p><strong>{event.actor_username}</strong> · {event.action.toLowerCase().replaceAll('_', ' ')}</p>
            <time dateTime={event.created_at} title={format(parseISO(event.created_at), 'PPpp')}>{formatDistanceToNow(parseISO(event.created_at), { addSuffix: true })}</time>
          </li>)}</ul>
          <div className="panel-body"><Button variant="ghost" size="sm" asChild><Link to={path + '/activity'}>View activity <ArrowRight size={13} /></Link></Button></div>
        </> : activity.isPending ? <div className="skeleton" /> : <EmptyState title={activity.isError ? 'Activity unavailable' : 'No activity yet'} />}
      </Panel>}
    </div>
    {updated > 0 && <p className="refresh-note">{refreshing ? 'Refreshing · ' : ''}Last successful refresh {new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit', second: '2-digit', timeZone: trends.data?.timezone ?? 'Asia/Karachi' }).format(updated)} ({trends.data?.timezone ?? 'Asia/Karachi'})</p>}
  </>
}
export function OverviewPage() { return <Dashboard full={false} /> }
export function AnalyticsPage() { return <Dashboard full /> }
