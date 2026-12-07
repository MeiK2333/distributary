import { request } from './request'

export interface ProblemBrief {
  display_id: string
  title: string
  mode: 'standard' | 'special'
  // 列表页摘要：testdata_passed 是通过全部流程的测试点数；四类资源要求已编译通过
  testdata_count: number
  testdata_passed: number
  generator: boolean
  validator: boolean
  solver: boolean
  checker: boolean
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

export interface ProblemCreate {
  display_id: string
  title: string
}

export function createProblem(payload: ProblemCreate): Promise<ProblemDetail> {
  return request<ProblemDetail>('/api/problems', { method: 'POST', body: payload })
}

export function deleteProblem(displayId: string): Promise<void> {
  return request<void>(`/api/problems/${encodeURIComponent(displayId)}`, { method: 'DELETE' })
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
  // null = 未执行
  validated: boolean | null
  solved: boolean | null
  checked: boolean | null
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

// ---- Tests 诊断输出：各执行阶段最近一次的 stdout / stderr（各截前 8 KiB）----

export interface TestDiagnostics {
  generator_id: number | null
  validator_id: number | null
  solver_id: number | null
  checker_id: number | null
  generator_stdout: string
  generator_stderr: string
  validator_stdout: string
  validator_stderr: string
  solver_stdout: string
  solver_stderr: string
  checker_stdout: string
  checker_stderr: string
}

export function getTestDiagnostics(displayId: string, testId: number): Promise<TestDiagnostics> {
  return request<TestDiagnostics>(
    `/api/problems/${encodeURIComponent(displayId)}/tests/${testId}/diagnostics`,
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

/** 上传一对 .in / .ans 文件创建测试点（multipart）。 */
export function uploadTest(
  displayId: string,
  name: string,
  input: File,
  output: File,
): Promise<TestItem> {
  const form = new FormData()
  form.set('name', name)
  form.set('input', input)
  form.set('output', output)
  return request<TestItem>(`/api/problems/${encodeURIComponent(displayId)}/tests/upload`, {
    method: 'POST',
    body: form,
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

// ---- Tests 执行：提交即返回，结论由 worker 回写 TestItem 的 validated / solved / checked ----

export interface TestExecute {
  task_id: string
}

export function executeTest(displayId: string, testId: number): Promise<TestExecute> {
  return request<TestExecute>(
    `/api/problems/${encodeURIComponent(displayId)}/tests/${testId}/execute`,
    { method: 'POST' },
  )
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
  expected?: string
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

// 每题最多一项的资源（generator / validator / checker）：列表接口直接返回该项，404 表示没有
export function getSingleCodeAsset(displayId: string, kind: CodeAssetKind): Promise<CodeAssetItem> {
  return request<CodeAssetItem>(assetUrl(displayId, kind))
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

export interface ValidatorBuild {
  status: string | null
  log: string
  time_ms: number
  memory_bytes: number
}

export type ValidatorRunStatus = 'ok' | 'failed' | 'error' | 'incomplete'

export interface ValidatorRun {
  run_id: string
  status: ValidatorRunStatus
  error: string
  build: ValidatorBuild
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

// ---- 执行链路资源就绪状态：单请求替代逐类轮询（generator/validator/checker 需编译通过，solver 需标程且编译通过） ----

export interface Readiness {
  generator: boolean
  validator: boolean
  solver: boolean
  checker: boolean
}

export function getReadiness(displayId: string): Promise<Readiness> {
  return request<Readiness>(`/api/problems/${encodeURIComponent(displayId)}/readiness`)
}

// ---- Tests 批量执行：逐行结论进 tests 表，批次终态在 run 目录的 status.json ----

export interface TestExecuteAll {
  run_id: string
  test_ids: number[]
}

export type TestBatchRunStatus = 'ok' | 'failed' | 'error' | 'incomplete'

export interface TestBatchRun {
  run_id: string
  status: TestBatchRunStatus
  error: string
  finished_at: string | null
}

export function executeAllTests(displayId: string): Promise<TestExecuteAll> {
  return request<TestExecuteAll>(
    `/api/problems/${encodeURIComponent(displayId)}/tests/execute-all`,
    { method: 'POST' },
  )
}

export function getTestBatchRun(displayId: string, runId: string): Promise<TestBatchRun> {
  return request<TestBatchRun>(
    `/api/problems/${encodeURIComponent(displayId)}/tests/execute-all/${runId}`,
  )
}

// ---- Generator 生成：产出直接入库成 tests 行，批次终态在 run 目录的 status.json ----

export interface GeneratorCaseIn {
  name: string
  args: string
}

export interface GeneratorRunStart {
  run_id: string
  cases: GeneratorCaseIn[]
}

export interface GeneratorRunCase {
  index: number
  args: string
  name: string
  test_id: number | null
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
  cases: GeneratorRunCase[]
  finished_at: string | null
}

export function startGeneratorRun(
  displayId: string,
  generatorId: number,
  cases: GeneratorCaseIn[],
): Promise<GeneratorRunStart> {
  return request<GeneratorRunStart>(
    `/api/problems/${encodeURIComponent(displayId)}/generator/${generatorId}/runs`,
    { method: 'POST', body: { cases } },
  )
}

export function getGeneratorRun(
  displayId: string,
  generatorId: number,
  runId: string,
): Promise<GeneratorRun> {
  return request<GeneratorRun>(
    `/api/problems/${encodeURIComponent(displayId)}/generator/${generatorId}/runs/${runId}`,
  )
}
