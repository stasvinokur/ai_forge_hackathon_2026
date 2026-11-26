import { expect, test } from 'vitest'
import { splitChatQuantities } from '../src/domain/chatQuantities'

test.each([
  ['Норма — 400–700 кПа (0,4…0,7 МПа).', ['400–700 кПа', '0,4…0,7 МПа']],
  ['Момент 120 ± 5 Н·м при 80 °C и 1500 об/мин.', ['120 ± 5 Н·м', '80 °C', '1500 об/мин']],
  ['Код F02 и страница 19. 1. Проверка. 300 кПа/мин.', []],
])('выделяет величины, сохраняя исходный текст: %s', (text, expected) => {
  const parts = splitChatQuantities(text)
  expect(parts.map((part) => part.text).join('')).toBe(text)
  expect(parts.filter((part) => part.quantity).map((part) => part.text)).toEqual(expected)
})
