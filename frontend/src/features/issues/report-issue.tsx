import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { z } from 'zod'
import { api, apiError } from '@/api/client'
import type { components } from '@/api/schema'
import { Notice, PageHeader } from '@/components/common'
import { Button } from '@/components/ui/button'
import { useProject } from '@/layouts/project-context'
import { issuePath, projectPath } from './model'

const reportSchema = z.object({
  title: z.string().trim().min(1, 'Add a title.').max(200),
  description: z.string().trim().min(1, 'Describe the issue.'),
  steps_to_reproduce: z.string().trim().min(1, 'Describe how to reproduce the issue.'),
  expected_result: z.string().trim().min(1, 'Describe what should happen.'),
  actual_result: z.string().trim().min(1, 'Describe what actually happens.'),
  regression: z.string().trim().refine(
    (value) => !value || (/^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))),
    'Use a positive bug ID.',
  ),
})

type ReportForm = z.infer<typeof reportSchema>
const details = [
  { name: 'description', label: 'Description', placeholder: 'Include the affected feature and environment' },
  { name: 'steps_to_reproduce', label: 'Steps to reproduce', placeholder: '1. Open…\n2. Select…' },
  { name: 'expected_result', label: 'Expected result', placeholder: 'What should happen?' },
  { name: 'actual_result', label: 'Actual result', placeholder: 'What happened instead?' },
] as const

export function ReportIssuePage() {
  const project = useProject()
  const navigate = useNavigate()
  const cache = useQueryClient()
  const form = useForm<ReportForm>({
    resolver: zodResolver(reportSchema),
    defaultValues: { title: '', description: '', steps_to_reproduce: '', expected_result: '', actual_result: '', regression: '' },
  })
  const { register, formState: { errors }, handleSubmit, setError } = form
  const report = useMutation({
    mutationFn: async ({ regression, ...values }: ReportForm) => {
      const { data } = await api.post<components['schemas']['Bug']>(`${projectPath(project.id)}/bugs/`, {
        ...values,
        ...(regression ? { regression_of_id: Number(regression) } : {}),
      })
      return data
    },
    onSuccess: (data) => {
      void cache.invalidateQueries({ queryKey: ['project', project.id] })
      toast.success('Issue reported')
      navigate(issuePath(project.id, data.id))
    },
    onError: (error) => {
      const problem = apiError(error)
      for (const [field, messages] of Object.entries(problem.fields ?? {})) {
        const name = field === 'regression_of_id' ? 'regression' : field as keyof ReportForm
        if (name in form.getValues()) setError(name, { message: Array.isArray(messages) ? messages.join(' ') : String(messages) })
      }
    },
  })
  return (
    <div className="stack">
      <PageHeader title="Report an issue" description={`Create a new issue for ${project.name}.`}>
        <Button variant="ghost" asChild><Link to={`${projectPath(project.id)}/issues`}>Cancel</Link></Button>
      </PageHeader>
      <section className="panel issue-report-panel">
        <form className="form-grid issue-report-form" onSubmit={handleSubmit((values) => report.mutate(values))}>
          {report.isError && <Notice tone="error">{apiError(report.error).message}</Notice>}
          <label className="field">
            <span>Title</span>
            <input autoFocus className="input" maxLength={200} placeholder="A short summary of the problem" {...register('title')} aria-invalid={Boolean(errors.title)} aria-describedby={errors.title ? 'issue-title-error' : undefined} />
            {errors.title && <span className="issue-form-error" id="issue-title-error">{errors.title.message}</span>}
          </label>
          {details.map(({ name, label, placeholder }) => (
            <label className="field" key={name}>
              <span>{label}</span>
              <textarea className="textarea" rows={name === 'description' ? 4 : 3} placeholder={placeholder} {...register(name)} aria-invalid={Boolean(errors[name])} aria-describedby={errors[name] ? `issue-${name}-error` : undefined} />
              {errors[name] && <span className="issue-form-error" id={`issue-${name}-error`}>{errors[name]?.message}</span>}
            </label>
          ))}
          <label className="field">
            <span>Regression reference <span className="muted">(optional)</span></span>
            <input className="input" inputMode="numeric" placeholder="Original released bug ID" {...register('regression')} aria-invalid={Boolean(errors.regression)} aria-describedby={errors.regression ? 'issue-regression-error' : undefined} />
            {errors.regression && <span className="issue-form-error" id="issue-regression-error">{errors.regression.message}</span>}
          </label>
          <div className="actions">
            <Button type="submit" disabled={report.isPending}>{report.isPending ? 'Reporting…' : 'Report issue'}</Button>
          </div>
        </form>
      </section>
    </div>
  )
}
