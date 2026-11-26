import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { App } from './App'

test('показывает стартовый экран на главной странице', () => {
  render(<App />)

  expect(screen.getByRole('heading', { level: 1, name: 'Цифровой механик' })).toBeTruthy()
})
