import { useEffect, useMemo, useState } from 'react'
import type { CitationTarget } from '../domain/chat'
import type { HighlightStatus } from '../domain/pdfPage'
import { ApiError } from './ports'
import type { MechanicApi } from './ports'

type Page = { url: string; highlightStatus: HighlightStatus } | { error: string; outOfRange?: true }

export function usePdfPage(api: MechanicApi, { citation, highlight }: CitationTarget, neighboring: boolean) {
  const { designation, doc_id, pdf_page } = citation
  const request = useMemo(() => ({
    api, target: { citation: { designation, doc_id, pdf_page }, highlight }, neighboring,
  }), [api, designation, doc_id, pdf_page, highlight, neighboring])
  const [result, setResult] = useState<{ request: typeof request; page: Page }>()

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let url: string | undefined
    async function load() {
      try {
        const { image, highlightStatus } = await request.api.getPdfPage(request.target, signal)
        if (signal.aborted) return
        url = URL.createObjectURL(image)
        setResult({ request, page: { url, highlightStatus } })
      } catch (error) {
        if (signal.aborted) return
        const status = error instanceof ApiError ? error.status : undefined
        if (request.neighboring && (status === 404 || status === 422)) {
          setResult({ request, page: { error: 'Страница вне документа', outOfRange: true } })
        } else {
          setResult({ request, page: { error: status === 404
            ? 'Руководство не загружено.'
            : 'Не удалось загрузить страницу руководства.' } })
        }
      }
    }
    void load()
    return () => {
      controller.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [request])

  return result?.request === request ? result.page : undefined
}
