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
  generator_id: number | null
  validator_id: number | null
  solver_id: number | null
  checker_id: number | null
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
  // 编译校验结果（异步校验接入前恒为 false / 空）
  compiled: boolean
  stdout: string
  stderr: string
  // 仅 solver
  standard?: boolean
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
  payload: { language: string; code: string; standard?: boolean },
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

// ---- Generator 执行：结果只落在本地目录，接口只做同步触发与目录读取 ----

export interface GeneratorRunCreate {
  cases: { args: string }[]
}

export interface GeneratorFile {
  index: number
  size: number
}

export interface GeneratorRunBrief {
  run_id: string
  mtime: string
  completed: boolean
  files: GeneratorFile[]
  total_bytes: number
}

export interface GeneratorBuild {
  status: string | null
  log: string
  time_ms: number
  memory_bytes: number
}

export interface GeneratorCaseResult {
  index: number
  args: string
  verdict: string | null
  in_size: number
  time_ms: number
  cpu_time_ms: number
  memory_bytes: number
  exit_code: number | null
  signal: number | null
  message: string
  stderr: string
}

export type GeneratorRunStatus = 'ok' | 'failed' | 'error' | 'incomplete'

export interface GeneratorRun {
  run_id: string
  status: GeneratorRunStatus
  error: string
  build: GeneratorBuild
  cases: GeneratorCaseResult[]
  files: GeneratorFile[]
  total_bytes: number
  finished_at: string | null
}

export interface GeneratorCaseInput {
  input: string
  truncated: boolean
  size: number
}

function runsUrl(displayId: string, generatorId: number, runId?: string): string {
  const base = `/api/problems/${encodeURIComponent(displayId)}/generator/${generatorId}/runs`
  return runId === undefined ? base : `${base}/${runId}`
}

/** 同步执行一次生成：返回这次的结果；仍在执行时后端返回 504（detail 带 run_id）。 */
export function startGeneratorRun(
  displayId: string,
  generatorId: number,
  payload: GeneratorRunCreate,
): Promise<GeneratorRun> {
  return request<GeneratorRun>(runsUrl(displayId, generatorId), { method: 'POST', body: payload })
}

export function listGeneratorRuns(
  displayId: string,
  generatorId: number,
): Promise<GeneratorRunBrief[]> {
  return request<GeneratorRunBrief[]>(runsUrl(displayId, generatorId))
}

export function getGeneratorRun(
  displayId: string,
  generatorId: number,
  runId: string,
): Promise<GeneratorRun> {
  return request<GeneratorRun>(runsUrl(displayId, generatorId, runId))
}

export function getGeneratorCaseInput(
  displayId: string,
  generatorId: number,
  runId: string,
  index: number,
): Promise<GeneratorCaseInput> {
  return request<GeneratorCaseInput>(
    `${runsUrl(displayId, generatorId, runId)}/cases/${index}/input`,
  )
}

export function deleteGeneratorRun(
  displayId: string,
  generatorId: number,
  runId: string,
): Promise<void> {
  return request<void>(runsUrl(displayId, generatorId, runId), { method: 'DELETE' })
}

// ---- Validator 执行：结果只落在本地目录，不留历史，接口只做同步触发与目录读取 ----

export interface ValidatorRunCreate {
  test_ids: number[]
}

export interface ValidatorCaseResult {
  test_id: number
  name: string
  verdict: string | null
  time_ms: number
  cpu_time_ms: number
  memory_bytes: number
  exit_code: number | null
  signal: number | null
  message: string
  stderr: string
}

export type ValidatorRunStatus = 'ok' | 'failed' | 'error' | 'incomplete'

export interface ValidatorRun {
  run_id: string
  status: ValidatorRunStatus
  error: string
  build: GeneratorBuild
  cases: ValidatorCaseResult[]
  finished_at: string | null
}

function validatorRunsUrl(displayId: string, validatorId: number, runId?: string): string {
  const base = `/api/problems/${encodeURIComponent(displayId)}/validator/${validatorId}/runs`
  return runId === undefined ? base : `${base}/${runId}`
}

/** 同步执行一次校验：返回这次的结果；仍在执行时后端返回 504（detail 带 run_id）。 */
export function startValidatorRun(
  displayId: string,
  validatorId: number,
  payload: ValidatorRunCreate,
): Promise<ValidatorRun> {
  return request<ValidatorRun>(validatorRunsUrl(displayId, validatorId), {
    method: 'POST',
    body: payload,
  })
}

export function getValidatorRun(
  displayId: string,
  validatorId: number,
  runId: string,
): Promise<ValidatorRun> {
  return request<ValidatorRun>(validatorRunsUrl(displayId, validatorId, runId))
}
