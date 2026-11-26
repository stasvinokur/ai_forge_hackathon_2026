import { useEffect, useState } from 'react'
import type { CitationTarget } from '../domain/chat'
import { ApiError } from './ports'
import type { MechanicApi } from './ports'

type Page = { url: string } | { error: string }

export function usePdfPage(api: MechanicApi, { citation, highlight }: CitationTarget) {
  const [page, setPage] = useState<Page>()
  const { designation, doc_id, pdf_page } = citation

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let url: string | undefined
    async function load() {
      try {
        const image = await api.getPdfPage({ citation: { designation, doc_id, pdf_page }, highlight }, signal)
        if (signal.aborted) return
        url = URL.createObjectURL(image)
        setPage({ url })
      } catch (error) {
        if (!signal.aborted) {
          setPage({ error: error instanceof ApiError && error.status === 404
            ? 'Руководство не загружено.'
            : 'Не удалось загрузить страницу руководства.' })
        }
      }
    }
    void load()
    return () => {
      controller.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [api, designation, doc_id, pdf_page, highlight])

  return page
}
