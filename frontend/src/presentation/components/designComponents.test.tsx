import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { Plate } from './Plate'
import { ScoreRing } from './ScoreRing'
import { Sparkline } from './Sparkline'
import { StatusPill } from './StatusPill'

afterEach(cleanup)

test('Plate озвучивает кириллицу и регион, показывает цифры и RUS', () => {
  render(<Plate vehicleId="T792HO98" size="lg" />)

  const plate = screen.getByRole('img', { name: 'Госномер Т 792 НО 98' })
  expect(within(plate).getByText('792')).toBeTruthy()
  expect(within(plate).getByText('RUS')).toBeTruthy()
})

test('Plate показывает исходный идентификатор, для которого нет номера и региона', () => {
  render(<Plate vehicleId="G-112" />)

  const plate = screen.getByRole('img', { name: 'Госномер G-112' })
  expect(plate.textContent).toBe('G-112')
})

test('StatusPill показывает статус текстом и анимирует скрытую от скринридера точку по запросу', () => {
  const { container, rerender } = render(<StatusPill tone="danger" pulse>Отклонение</StatusPill>)

  expect(screen.getByText('Отклонение').classList.contains('wrap-break-word')).toBe(true)
  expect(container.querySelector('[aria-hidden="true"]')?.classList.contains('animate-pulse')).toBe(true)

  rerender(<StatusPill tone="ok">Норма</StatusPill>)

  expect(screen.getByText('Норма')).toBeTruthy()
  expect(container.querySelector('[aria-hidden="true"]')?.classList.contains('animate-pulse')).toBe(false)
})

test('ScoreRing показывает и озвучивает уровень отклонения и порог', () => {
  render(<ScoreRing score={0.85} threshold={0.5} greyZone={[0.3, 0.5]} tone="danger" />)

  expect(screen.getByRole('img', { name: 'Уровень отклонения 0,85 при пороге 0,5' })).toBeTruthy()
  expect(screen.getByText('0,85')).toBeTruthy()
  expect(screen.getByText('порог 0,5')).toBeTruthy()
})

test('ScoreRing отличает отсутствие данных от нулевого уровня отклонения', () => {
  const { rerender } = render(<ScoreRing score={null} threshold={0.5} greyZone={[0.3, 0.5]} tone="neutral" />)

  expect(screen.getByRole('img', { name: 'Уровень отклонения недоступен, порог 0,5' })).toBeTruthy()
  expect(screen.getByText('—')).toBeTruthy()

  rerender(<ScoreRing score={0} threshold={0.5} greyZone={[0.3, 0.5]} tone="ok" />)

  expect(screen.getByRole('img', { name: 'Уровень отклонения 0,00 при пороге 0,5' })).toBeTruthy()
})

test('Sparkline озвучивает отсутствие показателя и рисует разрыв и пунктир порога', () => {
  render(<Sparkline scores={[0, 0.25, null, 0.75, 1]} threshold={0.5} tone="danger" width={48} height={24} />)

  const chart = screen.getByRole('img', { name: 'Динамика уровня отклонения: 0 → 0,25 → нет показателя → 0,75 → 1. Порог 0,5' })
  expect(Array.from(chart.querySelectorAll('polyline'), (line) => line.getAttribute('points'))).toEqual(['4,20 14,16', '34,8 44,4'])
  expect(chart.querySelector('line[stroke-dasharray="3 3"]')?.getAttribute('y1')).toBe('12')
})

test('Sparkline отображает отдельную точку перед пропуском показателя', () => {
  render(<Sparkline scores={[0.25, null]} threshold={0.5} tone="neutral" />)

  const chart = screen.getByRole('img', { name: /0,25 → нет показателя/ })
  expect(chart.querySelectorAll('polyline')).toHaveLength(0)
  expect(chart.querySelectorAll('circle')).toHaveLength(1)
})
