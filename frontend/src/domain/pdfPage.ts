export type HighlightStatus = 'found' | 'partial' | 'not_found' | 'none'

export function adjacentPdfPage(page: number, direction: -1 | 1): number | undefined {
  const adjacent = page + direction
  return adjacent >= 1 ? adjacent : undefined
}

export function highlightNotice(status: HighlightStatus | undefined, hasExcerpt: boolean): string | undefined {
  if (status === 'not_found') return hasExcerpt
    ? 'Цитата на этой странице не найдена — проверьте текст фрагмента'
    : 'Фраза для подсветки на этой странице не найдена.'
  if (status === 'partial') return hasExcerpt ? 'Найдена часть цитаты' : 'Найдена часть фразы для подсветки.'
}
