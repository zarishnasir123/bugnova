import * as Menu from '@radix-ui/react-dropdown-menu'
import { useQuery } from '@tanstack/react-query'
import { BarChart3, ChevronDown, ChevronRight, CircleHelp, ClipboardCheck, Command, DoorOpen, FolderKanban, Gauge, History, LayoutGrid, List, Menu as MenuIcon, Monitor, Moon, PanelLeft, Plus, Rocket, Search, Settings, Sun, UserRound, Users, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, Navigate, NavLink, Outlet, useLocation, useMatch, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { api, apiError } from '@/api/client'
import { Brand, EmptyState, initials, Notice, Spinner } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useAuth } from '@/features/auth/auth'
import { useProjects, type ProjectDetail, type ProjectSummary } from '@/features/projects-data'
import { useDebouncedValue } from '@/hooks/use-debounced-value'
import { ProjectContext } from '@/layouts/project-context'
import { useTheme, type Theme } from '@/providers/theme'
import type { components } from '@/api/schema'

const routes = [
  { path: '', label: 'Overview', icon: LayoutGrid },
  { path: '/issues', label: 'All issues', icon: List },
  { path: '/board', label: 'Board', icon: FolderKanban },
  { path: '/assignments', label: 'My assignments', icon: UserRound },
  { path: '/qa', label: 'QA queue', icon: ClipboardCheck },
  { path: '/releases', label: 'Releases', icon: Rocket },
  { path: '/analytics', label: 'Analytics', icon: BarChart3 },
  { path: '/team', label: 'Team', icon: Users },
  { path: '/activity', label: 'Activity', icon: History },
]
type ProjectSource = ProjectSummary | ProjectDetail
const documentationUrl = (import.meta.env.VITE_API_BASE_URL?.trim() || '/api').replace(/\/+$/, '') + '/docs/'

export function ThemeMenu() {
  const { theme, setTheme } = useTheme()
  const choices = [{ value: 'dark', label: 'Dark', Icon: Moon }, { value: 'light', label: 'Light', Icon: Sun }, { value: 'system', label: 'System', Icon: Monitor }] as const
  const Selected = choices.find(choice => choice.value === theme)?.Icon ?? Moon
  return <Menu.Root><Menu.Trigger asChild><Button variant="ghost" size="icon" aria-label="Change theme"><Selected size={16} /></Button></Menu.Trigger>
    <Menu.Portal><Menu.Content align="end" className="menu" sideOffset={5}>
      <Menu.Label className="menu-label">Theme</Menu.Label>
      <Menu.RadioGroup value={theme} onValueChange={value => setTheme(value as Theme)}>
        {choices.map(({ value, label, Icon }) => <Menu.RadioItem className="menu-item" key={value} value={value}><Icon size={14} />{label}<Menu.ItemIndicator aria-label="Selected">•</Menu.ItemIndicator></Menu.RadioItem>)}
      </Menu.RadioGroup>
    </Menu.Content></Menu.Portal>
  </Menu.Root>
}

function ProjectSwitcher({ project, projects, close }: { project?: ProjectSource; projects: ProjectSummary[]; close: () => void }) {
  const navigate = useNavigate()
  return <Menu.Root>
    <Menu.Trigger asChild><button type="button" className="project-select" aria-label="Switch project">
      <span className="avatar">{project ? project.key.slice(0, 2) : <FolderKanban size={14} />}</span>
      <span className="project-select-name">{project?.name ?? 'My projects'}</span><ChevronDown size={13} className="muted" />
    </button></Menu.Trigger>
    <Menu.Portal><Menu.Content align="start" sideOffset={6} className="menu">
      <Menu.Label className="menu-label">Projects</Menu.Label>
      {projects.map(item => <Menu.Item key={item.id} className="menu-item" onSelect={() => { navigate(`/projects/${item.id}`); close() }}><span className="mono muted">{item.key}</span> {item.name}</Menu.Item>)}
      {Boolean(projects.length) && <Menu.Separator className="menu-separator" />}
      <Menu.Item className="menu-item" onSelect={() => { navigate('/projects'); close() }}><FolderKanban size={14} /> All projects</Menu.Item>
    </Menu.Content></Menu.Portal>
  </Menu.Root>
}

function CommandPalette({ project, open, setOpen }: { project?: ProjectSource; open: boolean; setOpen: (open: boolean) => void }) {
  const [text, setText] = useState('')
  const search = useDebouncedValue(text.trim())
  const navigate = useNavigate()
  const bugs = useQuery({
    queryKey: ['project', project?.id, 'command-search', search],
    enabled: open && Boolean(project) && search.length >= 2,
    queryFn: async ({ signal }) => (await api.get<components['schemas']['BugPage']>(`/projects/${project?.id}/bugs/`, { signal, params: { search } })).data.results,
  })
  const known = [{ label: 'My projects', path: '/projects' }, { label: 'Account settings', path: '/settings' },
    ...(project ? routes.map(route => ({ label: route.label, path: `/projects/${project.id}${route.path}` })) : [])]
    .filter(option => option.label.toLowerCase().includes(text.trim().toLowerCase()))
  const results = [...known, ...(bugs.data ?? []).slice(0, 6).map(bug => ({ label: `${project?.key}-${bug.id}  ${bug.title}`, path: `/projects/${project?.id}/issues/${bug.id}` }))]
  function go(path: string) { setOpen(false); setText(''); navigate(path) }
  return <Dialog open={open} onOpenChange={value => { setOpen(value); if (!value) setText('') }}><DialogContent className="command-shell">
    <DialogHeader><DialogTitle>Jump to</DialogTitle><DialogDescription>Find a page or search this project’s issues.</DialogDescription></DialogHeader>
    <input className="input" aria-label="Search issues and pages" placeholder="Search issues and pages..." value={text} onChange={event => setText(event.target.value)}
      onKeyDown={event => {
        if (event.key === 'Enter' && results[0]) { event.preventDefault(); go(results[0].path) }
        if (event.key === 'ArrowDown') {
          event.preventDefault()
          event.currentTarget.parentElement?.querySelector<HTMLButtonElement>('.command-row')?.focus()
        }
      }} />
    <div className="command-results">
      {results.map(option => <button type="button" className="command-row" key={option.path} onClick={() => go(option.path)}
        onKeyDown={event => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            const item = event.key === 'ArrowDown' ? event.currentTarget.nextElementSibling : event.currentTarget.previousElementSibling
            const field = event.currentTarget.parentElement?.parentElement?.querySelector<HTMLInputElement>('input')
            if (item instanceof HTMLElement) item.focus()
            else if (event.key === 'ArrowUp') field?.focus()
          }
        }}><ChevronRight size={14} />{option.label}</button>)}
      {bugs.isFetching && <Spinner label="Searching issues" />}
      {bugs.isError && <Notice tone="error">{apiError(bugs.error).message}</Notice>}
      {!results.length && !bugs.isFetching && !bugs.isError && <EmptyState title="No matches" />}
    </div>
  </DialogContent></Dialog>
}

function AccountMenu() {
  const { user, logout } = useAuth()
  const [confirm, setConfirm] = useState(false)
  const [pending, setPending] = useState(false)
  const navigate = useNavigate()
  return <>
    <Menu.Root><Menu.Trigger asChild><Button variant="ghost" size="icon" aria-label="Account menu"><span className="avatar">{initials(user?.username ?? '')}</span></Button></Menu.Trigger>
      <Menu.Portal><Menu.Content className="menu" align="end" sideOffset={6}>
        <Menu.Label className="menu-label">{user?.username}</Menu.Label>
        <Menu.Item className="menu-item" onSelect={() => navigate('/settings')}><Settings size={15} />Account settings</Menu.Item>
        <Menu.Item className="menu-item" onSelect={() => setConfirm(true)}><DoorOpen size={15} />Log out</Menu.Item>
      </Menu.Content></Menu.Portal>
    </Menu.Root>
    <Dialog open={confirm} onOpenChange={(open) => { if (!pending) setConfirm(open) }}><DialogContent>
      <DialogHeader><DialogTitle>Log out of BugNova?</DialogTitle><DialogDescription>Your current login session will end.</DialogDescription></DialogHeader>
      <DialogFooter><Button variant="outline" disabled={pending} onClick={() => setConfirm(false)}>Cancel</Button>
        <Button variant="destructive" disabled={pending} onClick={async () => {
          setPending(true)
          try { await logout(); navigate('/login', { replace: true }) }
          catch { toast.error('Server logout could not be confirmed. This browser session has ended.'); navigate('/login', { replace: true }) }
          finally { setPending(false); setConfirm(false) }
        }}>{pending ? 'Logging out...' : 'Log out'}</Button>
      </DialogFooter>
    </DialogContent></Dialog>
  </>
}

export function Workspace() {
  const projects = useProjects()
  const active = useMatch('/projects/:projectId/*')
  const location = useLocation()
  const current = projects.data?.find(item => item.id === Number(active?.params.projectId))
  const [collapsed, setCollapsed] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [command, setCommand] = useState(false)
  const prefix = current ? `/projects/${current.id}` : ''
  const activeTail = active?.params['*']?.split('/')[0]
  const currentLabel = current ? routes.find(route => route.path === `/${activeTail ?? ''}`)?.label ?? 'Overview'
    : location.pathname === '/settings' ? 'Account settings' : 'My projects'
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setCommand(value => !value)
      }
      if (event.key === 'Escape') setMobile(false)
    }
    addEventListener('keydown', shortcut)
    return () => removeEventListener('keydown', shortcut)
  }, [])
  return <div className="app-shell" data-collapsed={collapsed} data-mobile-open={mobile}>
    <button type="button" className="mobile-overlay" aria-label="Close navigation" onClick={() => setMobile(false)} />
    <aside id="workspace-sidebar" className="sidebar" aria-label="Workspace sidebar">
      <div className="sidebar-brand"><Link to="/projects" aria-label="BugNova home" onClick={() => setMobile(false)}><Brand compact={collapsed && !mobile} /></Link>
        <Button variant="ghost" size="icon" className="mobile-toggle" aria-label="Close navigation" onClick={() => setMobile(false)}><X size={16} /></Button>
      </div>
      <ProjectSwitcher project={current} projects={projects.data ?? []} close={() => setMobile(false)} />
      <nav className="sidebar-nav" aria-label="Workspace navigation">
        <div className="sidebar-label eyebrow">Workspace</div>
        {current ? routes.map(({ path, label, icon: Icon }) => <NavLink key={path || 'overview'} to={prefix + path} end={!path} className="nav-link" title={label} onClick={() => setMobile(false)}><Icon size={16} /><span className="nav-text">{label}</span></NavLink>)
          : <NavLink to="/projects" className="nav-link" title="My projects" onClick={() => setMobile(false)}><Gauge size={16} /><span className="nav-text">My projects</span></NavLink>}
      </nav>
      <nav className="sidebar-footer">
        <a href={documentationUrl} target="_blank" rel="noreferrer" className="nav-link" title="API documentation"><CircleHelp size={16} /><span className="nav-text">API documentation</span></a>
        <NavLink to="/settings" className="nav-link" title="Account settings" onClick={() => setMobile(false)}><Settings size={16} /><span className="nav-text">Account settings</span></NavLink>
      </nav>
    </aside>
    <div className="shell-main">
      <header className="topbar">
        <Button variant="ghost" size="icon" className="mobile-toggle" aria-label="Open navigation" aria-expanded={mobile} aria-controls="workspace-sidebar" onClick={() => setMobile(true)}><MenuIcon size={17} /></Button>
        <Button variant="ghost" size="icon" className="desktop-collapse" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed(value => !value)}><PanelLeft size={16} /></Button>
        <nav className="breadcrumbs" aria-label="Breadcrumb">
          <Link to="/projects">Projects</Link><ChevronRight size={12} />{current && <><Link to={prefix}>{current.name}</Link><ChevronRight size={12} /></>}<strong>{currentLabel}</strong>
        </nav>
        <Button type="button" className="top-search" variant="outline" aria-label="Open command palette" onClick={() => setCommand(true)}>
          <Search size={15} /><span>Search</span><kbd><Command size={9} /> K</kbd>
        </Button>
        {current && <Button asChild className="top-create"><Link to={prefix + '/issues/new'}><Plus size={16} /><span>New issue</span></Link></Button>}
        <ThemeMenu /><AccountMenu />
      </header>
      <main className="content"><Outlet /></main>
    </div>
    <CommandPalette project={current} open={command} setOpen={setCommand} />
  </div>
}

export function ProjectBoundary() {
  const { projectId } = useParams()
  const id = Number(projectId)
  const validId = Number.isSafeInteger(id) && id > 0
  const project = useQuery({
    queryKey: ['project', id, 'detail'], enabled: validId,
    queryFn: async ({ signal }) => (await api.get<ProjectDetail>(`/projects/${id}/`, { signal })).data,
  })
  if (!validId) return <Navigate to="/projects" replace />
  if (project.isPending) return <Spinner label="Loading workspace" />
  if (project.isError) {
    const error = apiError(project.error)
    return <div className="not-found"><span className="eyebrow">{error.status === 403 ? '403' : 'Project unavailable'}</span>
      <h1>{error.status === 403 ? 'Access denied' : 'Workspace unavailable'}</h1><p>{error.message}</p><Button asChild><Link to="/projects">Back to projects</Link></Button></div>
  }
  const { name, key, my_role: role, description } = project.data
  return <ProjectContext.Provider key={id} value={{ id, name, key, role, description }}><Outlet /></ProjectContext.Provider>
}
