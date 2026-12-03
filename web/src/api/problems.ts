import { request } from './request'

export interface ProblemBrief {
  display_id: string
  title: string
}

export interface ProblemPage {
  items: ProblemBrief[]
  total: number
  page: number
  page_size: number
}

export function listProblems(page: number, pageSize: number): Promise<ProblemPage> {
  return request<ProblemPage>(`/api/problems?page=${page}&page_size=${pageSize}`)
}
