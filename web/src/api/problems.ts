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

export type DisplayFormat = 'html' | 'markdown' | 'plain' | 'latex'
export type JudgeMode = 'standard' | 'special'
export type JudgeStyle = 'acm' | 'oi'

export interface ProblemDetail extends ProblemBrief {
  id: number
  user_id: number
  description: string
  time_limit: number
  memory_limit: number
  input_description: string
  output_description: string
  hint: string
  format: DisplayFormat
  mode: JudgeMode
  style: JudgeStyle
  created_at: string
  updated_at: string
}

export function getProblem(displayId: string): Promise<ProblemDetail> {
  return request<ProblemDetail>(`/api/problems/${encodeURIComponent(displayId)}`)
}

export interface ProblemUpdate {
  display_id?: string
  title?: string
  description?: string
  time_limit?: number
  memory_limit?: number
  input_description?: string
  output_description?: string
  hint?: string
  format?: DisplayFormat
  mode?: JudgeMode
  style?: JudgeStyle
}

export function updateProblem(displayId: string, payload: ProblemUpdate): Promise<ProblemDetail> {
  return request<ProblemDetail>(`/api/problems/${encodeURIComponent(displayId)}`, {
    method: 'PATCH',
    body: payload,
  })
}

export function listProblems(page: number, pageSize: number): Promise<ProblemPage> {
  return request<ProblemPage>(`/api/problems?page=${page}&page_size=${pageSize}`)
}
