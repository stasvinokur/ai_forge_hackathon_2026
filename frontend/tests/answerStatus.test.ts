// @vitest-environment node

import { expect, test } from 'vitest'
import { answerStatusView } from '../src/domain/answerStatus'

test.each([
  ['answered', 'Подтверждено руководством', 'green', 'Каждое число и шаг подтверждены цитатой из руководства этой машины.'],
  ['partial', 'Подтверждено частично', 'yellow', 'Часть шагов или чисел не нашлась в цитатах — проверьте по ссылкам.'],
  ['conflict', 'Руководства расходятся', 'orange', 'В руководствах разные значения — сравните таблицу ниже.'],
  ['refused', 'Вне руководств этой машины', 'grey', 'Вопрос относится к другому двигателю или узлу, которого нет у этой машины.'],
])('возвращает подпись, цвет и пояснение для %s', (status, label, tone, hint) => {
  expect(answerStatusView(status, { hasCitations: true, hasNearest: false })).toEqual({ label, tone, hint })
})

test('подписывает answered без цитат по данным проверки', () => {
  expect(answerStatusView('answered', { hasCitations: false, hasNearest: false })).toEqual({
    label: 'По данным проверки',
    tone: 'grey',
    hint: 'Ответ основан на результате проверки, ссылок на руководство в нём нет.',
  })
})

test.each([
  [false, 'В руководствах этой машины ответа не нашлось.'],
  [true, 'В руководствах этой машины ответа не нашлось. Ниже — ближайшие разделы.'],
] as const)('учитывает наличие ближайших разделов в пояснении not_found (%s)', (hasNearest, hint) => {
  expect(answerStatusView('not_found', { hasCitations: false, hasNearest })).toEqual({
    label: 'В руководстве нет ответа', tone: 'grey', hint,
  })
})

test.each([null, undefined, 'unknown', 'constructor'])('скрывает бейдж для статуса %s', (status) => {
  expect(answerStatusView(status, { hasCitations: false, hasNearest: false })).toBeUndefined()
})
