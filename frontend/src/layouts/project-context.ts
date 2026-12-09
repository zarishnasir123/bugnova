import { createContext, useContext } from 'react'

export type ProjectRole = 'LEAD' | 'DEVELOPER' | 'QA'

export interface ProjectContextValue {
  id: number
  key: string
  name: string
  role: ProjectRole
  description: string
}
export const ProjectContext = createContext<ProjectContextValue | null>(null)
export function useProject() {
  const value = useContext(ProjectContext)
  if (!value) throw new Error('Project pages require a project context.')
  return value
}
