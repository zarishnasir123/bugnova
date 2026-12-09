import { Component, Suspense, lazy, type ReactNode } from 'react'
import { Link, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/common'
import { useAuth } from '@/features/auth/auth'
import { ProjectBoundary, Workspace } from '@/layouts/workspace'

const LoginPage = lazy(() => import('@/features/auth/pages').then(module => ({ default: module.LoginPage })))
const RegisterPage = lazy(() => import('@/features/auth/pages').then(module => ({ default: module.RegisterPage })))
const ProjectsPage = lazy(() => import('@/features/projects').then(module => ({ default: module.ProjectsPage })))
const Overview = lazy(() => import('@/features/analytics').then(module => ({ default: module.OverviewPage })))
const Analytics = lazy(() => import('@/features/analytics').then(module => ({ default: module.AnalyticsPage })))
const Issues = lazy(() => import('@/features/issues').then(module => ({ default: module.IssuesPage })))
const IssueDetails = lazy(() => import('@/features/issues').then(module => ({ default: module.IssueDetailPage })))
const ReportIssue = lazy(() => import('@/features/issues').then(module => ({ default: module.ReportIssuePage })))
const Board = lazy(() => import('@/features/issues').then(module => ({ default: module.BoardPage })))
const Assignments = lazy(() => import('@/features/issues').then(module => ({ default: module.AssignmentsPage })))
const QA = lazy(() => import('@/features/issues').then(module => ({ default: module.QAQueuePage })))
const Releases = lazy(() => import('@/features/releases/pages').then(module => ({ default: module.ReleasesPage })))
const ReleaseDetails = lazy(() => import('@/features/releases/pages').then(module => ({ default: module.ReleaseDetailPage })))
const Team = lazy(() => import('@/features/members/pages').then(module => ({ default: module.TeamPage })))
const Activity = lazy(() => import('@/features/activity/pages').then(module => ({ default: module.ActivityPage })))
const Account = lazy(() => import('@/features/account/pages').then(module => ({ default: module.AccountPage })))

function RequireAuth() {
  const { user } = useAuth()
  const location = useLocation()
  return user ? <Outlet /> : <Navigate to="/login" state={{ from: location.pathname }} replace />
}
function GuestOnly() {
  const { user } = useAuth()
  return user ? <Navigate to="/projects" replace /> : <Outlet />
}

function ErrorPage({ forbidden = false }: { forbidden?: boolean }) {
  return <div className="not-found">
    <span className="eyebrow">{forbidden ? '403' : '404'}</span>
    <h1>{forbidden ? 'Permission denied' : 'Page not found'}</h1>
    <p>{forbidden ? 'Your current account cannot access this page.' : 'This page is missing or its address has changed.'}</p>
    <Button asChild><Link to="/projects">Back to projects</Link></Button>
  </div>
}

class RouteErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    if (this.state.failed) return <div className="not-found">
      <h1>This page could not load</h1><p>Try loading it again.</p>
      <Button onClick={() => this.setState({ failed: false })}>Try again</Button>
    </div>
    return this.props.children
  }
}

export default function App() {
  const location = useLocation()
  return <RouteErrorBoundary key={location.pathname}>
    <Suspense fallback={<div className="not-found"><Spinner label="Loading page" /></div>}>
      <Routes>
        <Route path="/" element={<Navigate to="/projects" replace />} />
        <Route element={<GuestOnly />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
        </Route>
        <Route element={<RequireAuth />}>
          <Route element={<Workspace />}>
            <Route path="/projects" element={<ProjectsPage />} />
            <Route path="/settings" element={<Account />} />
            <Route path="/403" element={<ErrorPage forbidden />} />
            <Route path="/projects/:projectId" element={<ProjectBoundary />}>
              <Route index element={<Overview />} />
              <Route path="issues" element={<Issues />} />
              <Route path="issues/new" element={<ReportIssue />} />
              <Route path="issues/:bugId" element={<IssueDetails />} />
              <Route path="board" element={<Board />} />
              <Route path="assignments" element={<Assignments />} />
              <Route path="qa" element={<QA />} />
              <Route path="releases" element={<Releases />} />
              <Route path="releases/:releaseId" element={<ReleaseDetails />} />
              <Route path="analytics" element={<Analytics />} />
              <Route path="team" element={<Team />} />
              <Route path="activity" element={<Activity />} />
              <Route path="*" element={<ErrorPage />} />
            </Route>
          </Route>
        </Route>
        <Route path="*" element={<ErrorPage />} />
      </Routes>
    </Suspense>
  </RouteErrorBoundary>
}
