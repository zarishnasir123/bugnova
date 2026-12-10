import { AlertCircle, Bug, Inbox, LoaderCircle, Mail } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

export const statusLabels: Record<string, string> = {
  NEW: 'New', TRIAGED: 'Triaged', IN_PROGRESS: 'In progress', READY_FOR_QA: 'Ready for QA', CLOSED: 'Closed',
  PLANNED: 'Planned', RELEASED: 'Released', READY: 'Ready', BLOCKED: 'Blocked',
  LEAD: 'Lead', DEVELOPER: 'Developer', QA: 'QA', CRITICAL: 'Critical', HIGH: 'High', MEDIUM: 'Medium',
  LOW: 'Low', URGENT: 'Urgent', NORMAL: 'Normal', UNTRIAGED: 'Untriaged',
}

export function Brand({ compact = false }: { compact?: boolean }) {
  return <span className="brand"><span className="brand-icon"><Bug size={18} strokeWidth={1.9} aria-hidden /></span>{!compact && <span>BugNova</span>}</span>
}
export function SiteFooter() {
  return (
    <footer className="site-footer">
      <span className="site-footer-credit">
        Made by{' '}
        <a className="site-footer-author" href="https://github.com/zarishnasir123" target="_blank" rel="noopener noreferrer" aria-label="zarishnasir on GitHub">
          zarishnasir
          <span className="site-footer-icon site-footer-icon-github" aria-hidden="true" />
        </a>
      </span>
      <a href="https://www.linkedin.com/in/zarish-nasir-43160a430/" target="_blank" rel="noopener noreferrer" aria-label="Zarish Nasir on LinkedIn" title="LinkedIn">
        <span className="site-footer-icon site-footer-icon-linkedin" aria-hidden="true" />
      </a>
      <a href="mailto:zarishnasir12345@gmail.com" aria-label="Email Zarish Nasir" title="Email Zarish Nasir">
        <Mail size={16} aria-hidden="true" />
      </a>
    </footer>
  )
}

export function PageHeader({ title, description, children }: { title: ReactNode; description?: ReactNode; children?: ReactNode }) {
  return <header className="page-header"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children && <div className="page-actions">{children}</div>}</header>
}
export function Notice({ children, tone = 'neutral' }: { children?: ReactNode; tone?: string }) {
  return <div className={cn('notice', (tone === 'error' || tone === 'danger' || tone === 'destructive') && 'notice-error')} role={tone === 'error' ? 'alert' : 'status'}><AlertCircle size={17} /><div>{children}</div></div>
}
export function StatusBadge({ status }: { status: string }) {
  return <span className="status-badge" data-status={status}><span aria-hidden />{statusLabels[status] ?? status.replaceAll('_', ' ')}</span>
}
export function Spinner({ label = 'Loading', className }: { label?: string; className?: string }) {
  return <div className={cn('spinner', className)} role="status"><LoaderCircle size={19} aria-hidden /> <span>{label}</span></div>
}
export function EmptyState({ title, description, children }: { title: ReactNode; description?: ReactNode; children?: ReactNode }) {
  return <div className="empty-state"><Inbox size={22} aria-hidden /><h3>{title}</h3>{description && <p>{description}</p>}{children}</div>
}
export function initials(value: string) {
  return value.trim().split(/[\s_-]+/).slice(0, 2).map(word => word[0]?.toUpperCase()).join('') || 'U'
}
