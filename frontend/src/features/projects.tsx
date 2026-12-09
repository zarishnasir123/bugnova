import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { z } from 'zod'
import { api, apiError } from '@/api/client'
import { EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '@/components/common'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { useAuth } from '@/features/auth/auth'
import { useProjects, type ProjectDetail } from '@/features/projects-data'

const projectForm = z.object({
  name: z.string().trim().min(1, 'Enter a project name.').max(200),
  key: z.string().trim().toUpperCase().min(1, 'Enter a project key.').max(12),
  description: z.string().trim(),
})

function CreateProject() {
  const { user } = useAuth()
  const [open, setOpen] = useState(false)
  const [failure, setFailure] = useState('')
  const client = useQueryClient()
  const form = useForm<z.infer<typeof projectForm>>({
    resolver: zodResolver(projectForm), defaultValues: { name: '', key: '', description: '' },
  })
  const create = useMutation({
    mutationFn: async (body: z.infer<typeof projectForm>) => (await api.post<ProjectDetail>('/projects/', body)).data,
    onSuccess: (project) => {
      void client.invalidateQueries({ queryKey: ['projects', user?.id] })
      toast.success(`${project.name} created`)
      setOpen(false)
      setFailure('')
      form.reset()
    },
    onError: (problem) => {
      const error = apiError(problem)
      setFailure(error.message)
      for (const field of ['name', 'key', 'description'] as const) {
        if (error.fields?.[field]?.[0]) form.setError(field, { message: error.fields[field][0] })
      }
    },
  })
  return <Dialog open={open} onOpenChange={(value) => { if (!create.isPending) { setOpen(value); setFailure('') } }}>
    <DialogTrigger asChild><Button><Plus size={15} /> Create project</Button></DialogTrigger>
    <DialogContent>
      <DialogHeader><DialogTitle>Create project</DialogTitle><DialogDescription>You’ll be the project Lead.</DialogDescription></DialogHeader>
      <form className="form-grid" onSubmit={form.handleSubmit((body) => create.mutate(body))}>
        {failure && <Notice tone="error">{failure}</Notice>}
        <label className="field">Project name<input {...form.register('name')} placeholder="Payments Platform" required />{form.formState.errors.name && <small>{form.formState.errors.name.message}</small>}</label>
        <label className="field">Project key<input {...form.register('key')} className="mono" placeholder="PAY" required />{form.formState.errors.key && <small>{form.formState.errors.key.message}</small>}</label>
        <label className="field">Description<textarea {...form.register('description')} rows={3} />{form.formState.errors.description && <small>{form.formState.errors.description.message}</small>}</label>
        <DialogFooter><Button variant="outline" disabled={create.isPending} onClick={() => setOpen(false)}>Cancel</Button><Button type="submit" disabled={create.isPending}>{create.isPending ? 'Creating...' : 'Create project'}</Button></DialogFooter>
      </form>
    </DialogContent>
  </Dialog>
}

export function ProjectsPage() {
  const projects = useProjects()
  const [search, setSearch] = useState('')
  const filtered = projects.data?.filter(({ name, key }) => `${name} ${key}`.toLowerCase().includes(search.trim().toLowerCase()))
  return <>
    <PageHeader title="My projects" description="Open a workspace to manage its issues, releases, and team."><CreateProject /></PageHeader>
    {projects.isPending ? <Spinner label="Loading your projects" /> : projects.isError ? <Notice tone="error">{apiError(projects.error).message} <Button variant="ghost" size="sm" onClick={() => void projects.refetch()}>Try again</Button></Notice>
      : <>
        {Boolean(projects.data?.length) && <label className="project-search"><Search size={15} /><input className="input" placeholder="Filter projects..." aria-label="Filter projects" value={search} onChange={event => setSearch(event.target.value)} /></label>}
        {filtered?.length ? <div className="project-grid">{filtered.map(project =>
          <Link key={project.id} className="panel project-card" to={`/projects/${project.id}`}>
            <div className="project-card-name"><span className="avatar">{project.key.slice(0, 2)}</span><h3>{project.name}</h3><ArrowUpRight className="muted" size={15} /></div>
            <div className="project-card-footer"><span className="mono muted">{project.key}</span><StatusBadge status={project.my_role} /></div>
          </Link>,
        )}</div> : <div className="panel"><EmptyState title={search ? 'No matching projects' : 'No projects yet'} description={search ? 'Try a different name or project key.' : 'Create a project or ask a project Lead to add you.'} /></div>}
      </>}
  </>
}
