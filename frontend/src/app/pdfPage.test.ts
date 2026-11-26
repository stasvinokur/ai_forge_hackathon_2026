import { expect, test } from 'vitest'
import { adjacentPdfPage, highlightNotice } from '../domain/pdfPage'

test('вычисляет соседние страницы и не выходит за нижнюю границу', () => {
  expect(adjacentPdfPage(1, -1)).toBeUndefined()
  expect(adjacentPdfPage(1, 1)).toBe(2)
  expect(adjacentPdfPage(286, -1)).toBe(285)
})

test('даёт плашку только для частичного и отсутствующего совпадений', () => {
  expect(highlightNotice('partial', true)).toBe('Найдена часть цитаты')
  expect(highlightNotice('not_found', true)).toBe('Цитата на этой странице не найдена — проверьте текст фрагмента')
  expect(highlightNotice('partial', false)).toBe('Найдена часть фразы для подсветки.')
  expect(highlightNotice('not_found', false)).toBe('Фраза для подсветки на этой странице не найдена.')
  expect(highlightNotice('found', true)).toBeUndefined()
  expect(highlightNotice('none', false)).toBeUndefined()
  expect(highlightNotice(undefined, false)).toBeUndefined()
})
