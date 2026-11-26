// @vitest-environment node

import { expect, test } from 'vitest'
import { selectedPartDesignations, toggleTicketPart } from '../src/domain/ticket'
import type { TicketPart } from '../src/domain/ticket'

const part: TicketPart = {
  designation: '236-1012010-А3', name: 'Масляный фильтр', qty: 2,
  doc_id: 'yamz236_rk', pdf_page: 231, from_kit: true, selected: true, condition: null,
}
const valve: TicketPart = { ...part, designation: '236-1011048-Б', name: null, selected: false }
const parts = [part, valve]

test('снимает и возвращает отметку детали, сохраняя исходный список', () => {
  const toggled = toggleTicketPart(parts, part.designation)

  expect(toggled).toEqual([{ ...part, selected: false }, valve])
  expect(toggleTicketPart(toggled, part.designation)).toEqual(parts)
  expect(parts.map(({ selected }) => selected)).toEqual([true, false])
  expect(toggleTicketPart(parts, 'чужой артикул')).toEqual(parts)
})

test('возвращает выбранные обозначения в порядке строк руководства', () => {
  expect(selectedPartDesignations(parts)).toEqual([part.designation])
  expect(selectedPartDesignations(toggleTicketPart(parts, valve.designation)))
    .toEqual([part.designation, valve.designation])
  expect(selectedPartDesignations(toggleTicketPart(parts, part.designation))).toEqual([])
  expect(selectedPartDesignations([])).toEqual([])
})
