import type { Extension } from '@codemirror/state'

// 语言包按需动态 import，各自独立 chunk；未登记的 language 一律按纯文本处理
const loaders: Record<string, () => Promise<Extension>> = {
  python: async () => (await import('@codemirror/lang-python')).python(),
  cpp: async () => (await import('@codemirror/lang-cpp')).cpp(),
  java: async () => (await import('@codemirror/lang-java')).java(),
}

export async function loadLanguage(key: string): Promise<Extension> {
  const loader = Object.hasOwn(loaders, key) ? loaders[key] : undefined
  return loader ? loader() : []
}
