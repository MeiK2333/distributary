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

export type TestSource = 'manual' | 'upload' | 'generator'

export interface TestItem {
  id: number
  name: string
  in_size: number
  ans_size: number
  score: number
  verified: boolean
  pretest: boolean
  sample: boolean
  source: TestSource
  created_at: string
  updated_at: string
}

export interface TestPage {
  items: TestItem[]
  total: number
  page: number
  page_size: number
}

export function listTests(displayId: string, page: number, pageSize: number): Promise<TestPage> {
  return request<TestPage>(
    `/api/problems/${encodeURIComponent(displayId)}/tests?page=${page}&page_size=${pageSize}`,
  )
}

export interface SampleItem {
  id: number
  name: string
  input: string
  output: string
}

export function listSamples(displayId: string): Promise<SampleItem[]> {
  return request<SampleItem[]>(`/api/problems/${encodeURIComponent(displayId)}/samples`)
}

export interface TestContent {
  input: string
  output: string
}

export function getTestContent(displayId: string, testId: number): Promise<TestContent> {
  return request<TestContent>(
    `/api/problems/${encodeURIComponent(displayId)}/tests/${testId}/content`,
  )
}

export function deleteTest(displayId: string, testId: number): Promise<void> {
  return request<void>(`/api/problems/${encodeURIComponent(displayId)}/tests/${testId}`, {
    method: 'DELETE',
  })
}

export function createTest(
  displayId: string,
  payload: { name: string; input?: string; output?: string },
): Promise<TestItem> {
  return request<TestItem>(`/api/problems/${encodeURIComponent(displayId)}/tests`, {
    method: 'POST',
    body: payload,
  })
}

export function updateTest(
  displayId: string,
  testId: number,
  payload: { name?: string; input?: string; output?: string; sample?: boolean; pretest?: boolean },
): Promise<TestItem> {
  return request<TestItem>(`/api/problems/${encodeURIComponent(displayId)}/tests/${testId}`, {
    method: 'PATCH',
    body: payload,
  })
}

// ---- Generator / Validator / Checker 共用的代码资源 ----

export type CodeAssetKind = 'generator' | 'validator' | 'checker' | 'solver'

export interface CodeAssetItem {
  id: number
  language: string
  code: string
  problem_id: number
  // 仅 solver
  standard?: boolean
  expected?: string
  last_run?: SolverRunBrief | null
  created_at: string
  updated_at: string
}

export interface CodeAssetPage {
  items: CodeAssetItem[]
  total: number
  page: number
  page_size: number
}

function assetUrl(displayId: string, kind: CodeAssetKind, itemId?: number): string {
  const base = `/api/problems/${encodeURIComponent(displayId)}/${kind}`
  return itemId === undefined ? base : `${base}/${itemId}`
}

export function listCodeAssets(
  displayId: string,
  kind: CodeAssetKind,
  page: number,
  pageSize: number,
): Promise<CodeAssetPage> {
  return request<CodeAssetPage>(`${assetUrl(displayId, kind)}?page=${page}&page_size=${pageSize}`)
}

export function getCodeAsset(
  displayId: string,
  kind: CodeAssetKind,
  itemId: number,
): Promise<CodeAssetItem> {
  return request<CodeAssetItem>(assetUrl(displayId, kind, itemId))
}

export function createCodeAsset(
  displayId: string,
  kind: CodeAssetKind,
  payload: { language: string; code: string; standard?: boolean; expected?: string },
): Promise<CodeAssetItem> {
  return request<CodeAssetItem>(assetUrl(displayId, kind), { method: 'POST', body: payload })
}

export function updateCodeAsset(
  displayId: string,
  kind: CodeAssetKind,
  itemId: number,
  payload: {
    language?: string
    code?: string
    standard?: boolean
    expected?: string
  },
): Promise<CodeAssetItem> {
  return request<CodeAssetItem>(assetUrl(displayId, kind, itemId), {
    method: 'PATCH',
    body: payload,
  })
}

export function deleteCodeAsset(
  displayId: string,
  kind: CodeAssetKind,
  itemId: number,
): Promise<void> {
  return request<void>(assetUrl(displayId, kind, itemId), { method: 'DELETE' })
}

// ---- Solver / Generator 执行 ----

export type RunStatus = 'pending' | 'running' | 'done' | 'error'

export interface SolverTestResult {
  test_id: number
  name: string
  verdict: string
  matched: boolean
  compared: boolean
  time_ms: number
  cpu_time_ms: number
  memory_bytes: number
  exit_code: number | null
  signal: number | null
  message: string
  stderr: string
}

export interface SolverRunBrief {
  id: number
  status: RunStatus
  ok: boolean | null
  build_status: string | null
  updated_at: string
}

export interface SolverRun extends SolverRunBrief {
  solver_id: number
  problem_id: number
  build_log: string
  build_time_ms: number
  build_memory_bytes: number
  error: string
  results: SolverTestResult[]
  created_at: string
}

function runUrl(displayId: string, solverId: number, runId?: number): string {
  const base = `/api/problems/${encodeURIComponent(displayId)}/solver/${solverId}/runs`
  return runId === undefined ? base : `${base}/${runId}`
}

export function startSolverRun(displayId: string, solverId: number): Promise<SolverRun> {
  return request<SolverRun>(runUrl(displayId, solverId), { method: 'POST' })
}

export function getSolverRun(
  displayId: string,
  solverId: number,
  runId: number,
): Promise<SolverRun> {
  return request<SolverRun>(runUrl(displayId, solverId, runId))
}

// ---- Generator 执行 ----

export interface GeneratorCase {
  args: string
  // 留空由后端随机补齐
  seed: number | null
}

export interface GeneratorCaseResult {
  index: number
  args: string
  seed: number
  verdict: string
  in_size: number
  time_ms: number
  cpu_time_ms: number
  memory_bytes: number
  exit_code: number | null
  signal: number | null
  message: string
  stderr: string
}

export interface GeneratorRunBrief {
  id: number
  status: RunStatus
  ok: boolean | null
  build_status: string | null
  updated_at: string
}

export interface GeneratorRun extends GeneratorRunBrief {
  generator_id: number
  problem_id: number
  build_log: string
  build_time_ms: number
  build_memory_bytes: number
  error: string
  cases: GeneratorCase[]
  results: GeneratorCaseResult[]
  created_at: string
  updated_at: string
}

function generatorRunUrl(displayId: string, generatorId: number, runId?: number): string {
  const base = `/api/problems/${encodeURIComponent(displayId)}/generator/${generatorId}/runs`
  return runId === undefined ? base : `${base}/${runId}`
}

export function startGeneratorRun(
  displayId: string,
  generatorId: number,
  cases: GeneratorCase[],
): Promise<GeneratorRun> {
  return request<GeneratorRun>(generatorRunUrl(displayId, generatorId), {
    method: 'POST',
    body: { cases },
  })
}

export function getGeneratorRun(
  displayId: string,
  generatorId: number,
  runId: number,
): Promise<GeneratorRun> {
  return request<GeneratorRun>(generatorRunUrl(displayId, generatorId, runId))
}

// 某个 case 生成的输入全文；run 详情不带，按需单独取
export function getGeneratorCaseInput(
  displayId: string,
  generatorId: number,
  runId: number,
  index: number,
): Promise<{ input: string }> {
  return request<{ input: string }>(
    `${generatorRunUrl(displayId, generatorId, runId)}/cases/${index}/input`,
  )
}
