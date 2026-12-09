import { useQuery } from '@tanstack/react-query'
import { api } from '@/api/client'
import { useAuth } from '@/features/auth/auth'
import type { ProjectRole } from '@/layouts/project-context'

export interface ProjectSummary { id: number; name: string; key: string; my_role: ProjectRole }
export interface ProjectDetail extends ProjectSummary { description: string; created_by: number }

export function useProjects() {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['projects', user?.id],
    enabled: Boolean(user),
    queryFn: async ({ signal }) => (await api.get<{ count: number; projects: ProjectSummary[] }>('/projects/', { signal })).data.projects,
  })
}
