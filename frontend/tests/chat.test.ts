// @vitest-environment node

import { expect, test } from 'vitest'
import type { AgentAnswer } from '../src/domain/agent'
import { presentAnswer } from '../src/domain/chat'

const introduction = 'В руководствах приведены разные значения.'
const recommendation = 'Перед работой согласуйте с главным механиком.'
const answerText = [
  introduction,
  '  | Значение | Документ | Страница PDF | Условие |  ',
  '\t| --- | --- | --- | --- |',
  '| 500 кПа | Руководство Б | 286 | На стенде |',
  'Вариант А | вариант Б',
  '| Условие продолжается в тексте.',
  'Конец обозначения |',
  recommendation,
].join('\r\n')

const answer: AgentAnswer = {
  kind: 'direct',
  status: 'conflict',
  sections: { answer: answerText },
  citations: [],
  refusal_reason: null,
}

test('убирает из текста строки таблицы при наличии структурированных нормативов', () => {
  const view = presentAnswer({
    ...answer,
    norms_conflict: [{ value: '500', unit: 'кПа', designation: 'Руководство Б', pdf_page: 286, condition: 'На стенде' }],
  }, 'ЯМЗ-236М2')

  expect(view.direct).toBe([
    introduction,
    'Вариант А | вариант Б',
    '| Условие продолжается в тексте.',
    'Конец обозначения |',
    recommendation,
  ].join('\n'))
})

test.each([{ norms_conflict: undefined }, { norms_conflict: null }, { norms_conflict: [] }])(
  'сохраняет строки таблицы без структурированных нормативов (%j)',
  (fields) => {
    expect(presentAnswer({ ...answer, ...fields }, 'ЯМЗ-236М2').direct).toBe(answerText)
  },
)
