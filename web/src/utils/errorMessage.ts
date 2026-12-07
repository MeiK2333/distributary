import { ApiError } from '@/api/request'

type Translate = (key: string) => string

/** 后端 detail 字符串 → i18n key；映射不上的保留原文。 */
const detailKeys: Record<string, string> = {
  'invalid credentials': 'errors.invalidCredentials',
  'username already exists': 'errors.usernameExists',
  'display_id already exists': 'errors.displayIdExists',
  'problem not found': 'errors.problemNotFound',
  'not authenticated': 'errors.notAuthenticated',
}

/**
 * 把请求异常转成当前语言的用户可读文案：
 * - detail 命中已知映射 → 对应文案；
 * - detail 是数组（FastAPI 422 的 Pydantic 结构化校验错误）→ 通用校验失败文案；
 * - 其余（如 "unknown export format: xxx"）→ 保留原文，兜底 errors.fallback。
 */
export function apiErrorMessage(err: unknown, t: Translate): string {
  if (!(err instanceof ApiError)) return t('errors.fallback')
  const detail = (err.data as { detail?: unknown } | null)?.detail
  if (Array.isArray(detail)) return t('errors.validation')
  if (typeof detail === 'string') {
    if (detail.startsWith('unknown export format')) return t('errors.unknownFormat')
    const key = detailKeys[detail]
    if (key) return t(key)
  }
  return err.message || t('errors.fallback')
}
