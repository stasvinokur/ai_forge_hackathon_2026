import babelParser from '@babel/eslint-parser'
import js from '@eslint/js'
import { defineConfig, globalIgnores } from 'eslint/config'
import boundaries from 'eslint-plugin-boundaries'

const layers = ['domain', 'application', 'infrastructure', 'presentation', 'app']
const sourceExtensions = '{js,jsx,mjs,cjs,ts,tsx,mts,cts}'

export default defineConfig([
  globalIgnores(['dist/']),
  js.configs.recommended,
  {
    files: ['**/*.{ts,tsx,mts,cts}'],
    languageOptions: {
      parser: babelParser,
      parserOptions: {
        requireConfigFile: false,
        babelOptions: {
          babelrc: false,
          configFile: false,
          parserOpts: { plugins: ['typescript', 'jsx'] },
        },
      },
    },
    rules: {
      // TypeScript checks these with knowledge of type declarations.
      'no-undef': 'off',
      'no-unused-vars': 'off',
    },
  },
  {
    files: [`src/**/*.${sourceExtensions}`],
    plugins: { boundaries },
    settings: {
      'boundaries/root-path': import.meta.dirname,
      'boundaries/elements': layers.map((type) => ({ type, pattern: `src/${type}` })),
      'import/resolver': {
        node: { extensions: ['.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.mts', '.cts', '.d.ts', '.json', '.css'] },
      },
    },
    rules: {
      'boundaries/no-unknown-files': 'error',
      'boundaries/dependencies': ['error', {
        default: 'disallow',
        checkAllOrigins: true,
        checkUnknownLocals: true,
        policies: [
          {
            from: { element: { types: ['application', 'infrastructure', 'presentation', 'app'] } },
            allow: { to: { module: { origin: 'external' } } },
          },
          {
            from: { element: { type: 'application' } },
            allow: { to: { element: { type: 'domain' } } },
          },
          {
            from: { element: { types: ['infrastructure', 'presentation'] } },
            allow: { to: { element: { types: ['application', 'domain'] } } },
          },
          {
            from: { element: { type: 'app' } },
            allow: { to: { element: { types: layers } } },
          },
        ],
      }],
    },
  },
  {
    files: [`src/domain/**/*.${sourceExtensions}`],
    rules: {
      'no-restricted-globals': ['error', {
        globals: ['fetch', 'XMLHttpRequest', 'WebSocket', 'localStorage', 'sessionStorage', 'window', 'document'],
        checkGlobalObject: true,
      }],
      'no-restricted-imports': ['error', {
        patterns: ['node:*', 'fs', 'fs/*', 'http', 'http2', 'https', 'net', 'tls', 'child_process'],
      }],
    },
  },
])
