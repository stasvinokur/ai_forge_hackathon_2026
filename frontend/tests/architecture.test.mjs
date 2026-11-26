// @vitest-environment node

import { fileURLToPath, URL } from 'node:url'
import { ESLint } from 'eslint'
import { expect, test } from 'vitest'

const eslint = new ESLint({ cwd: fileURLToPath(new URL('..', import.meta.url)) })

test.each([
  ['ts', "export const request = () => fetch('/api/health')", 'no-restricted-globals'],
  ['ts', 'export const origin = window.location.origin', 'no-restricted-globals'],
  ['ts', "export const request = () => globalThis.fetch('/api/health')", 'no-restricted-globals'],
  ['ts', "import 'node:fs'", 'no-restricted-imports'],
  ['mts', "import 'react'", 'boundaries/dependencies'],
  ['cts', "import 'react'", 'boundaries/dependencies'],
])('ESLint применяет правило к доменному файлу .%s (%s)', async (extension, source, rule) => {
  const [result] = await eslint.lintText(source, { filePath: `src/domain/probe.${extension}` })

  expect(result.messages.map(({ ruleId }) => ruleId)).toContain(rule)
})
