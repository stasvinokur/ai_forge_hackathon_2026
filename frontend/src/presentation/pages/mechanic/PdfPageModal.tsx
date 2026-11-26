import { useEffect, useRef, useState } from 'react'
import type { TouchEvent } from 'react'
import { usePdfPage } from '../../../application/pdfPage'
import type { MechanicApi } from '../../../application/ports'
import { formatCitation } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'

const fit = 100
const maxZoom = 300
const zoomStep = 25

type Point = { clientX: number; clientY: number }
type Gesture =
  | { kind: 'pinch'; distance: number; zoom: number }
  | { kind: 'swipe'; start: Point }

function distance(first: Point, second: Point) {
  return Math.hypot(second.clientX - first.clientX, second.clientY - first.clientY)
}

function clampZoom(value: number) {
  return Math.round(Math.max(fit, Math.min(maxZoom, value)))
}

export function PdfPageModal({ api, target, close }: { api: MechanicApi; target: CitationTarget; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const header = useRef<HTMLElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const gesture = useRef<Gesture | null>(null)
  const [zoom, setZoom] = useState(fit)
  const [imageFailed, setImageFailed] = useState(false)
  const page = usePdfPage(api, target)
  const title = formatCitation(target.citation)
  const url = page && 'url' in page ? page.url : undefined
  const error = page && 'error' in page ? page.error : imageFailed ? 'Не удалось открыть изображение страницы.' : undefined

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  function dismiss() {
    dialog.current?.close()
    close()
  }

  function startGesture(event: TouchEvent<HTMLDialogElement>) {
    const [first, second] = Array.from(event.touches)
    const touched = event.target as HTMLElement
    if (first && second && url && viewport.current?.contains(touched)) {
      gesture.current = { kind: 'pinch', distance: distance(first, second), zoom }
    } else if (first && !second && !touched.closest('button') &&
      (header.current?.contains(touched) || (zoom === fit && viewport.current?.scrollTop === 0))) {
      gesture.current = { kind: 'swipe', start: { clientX: first.clientX, clientY: first.clientY } }
    } else {
      gesture.current = null
    }
  }

  function moveGesture(event: TouchEvent<HTMLDialogElement>) {
    const current = gesture.current
    if (current?.kind !== 'pinch' || !current.distance || event.touches.length !== 2) return
    setZoom(clampZoom(current.zoom * distance(event.touches[0], event.touches[1]) / current.distance))
  }

  function finishGesture(event: TouchEvent<HTMLDialogElement>) {
    const current = gesture.current
    gesture.current = null
    const end = event.changedTouches[0]
    if (current?.kind !== 'swipe' || !end) return
    const down = end.clientY - current.start.clientY
    if (down > 64 && down > Math.abs(end.clientX - current.start.clientX)) dismiss()
  }

  return (
    <dialog
      ref={dialog}
      aria-labelledby="pdf-page-title"
      className="fixed inset-x-0 top-auto bottom-0 m-0 h-[90dvh] max-h-none w-full max-w-none overflow-hidden rounded-t-2xl border border-slate-600 bg-workspace text-slate-100 backdrop:bg-black/75 sm:inset-0 sm:m-auto sm:h-[88dvh] sm:w-[min(90vw,60rem)] sm:rounded-2xl"
      onCancel={(event) => { event.preventDefault(); dismiss() }}
      onTouchStart={startGesture}
      onTouchMove={moveGesture}
      onTouchEnd={finishGesture}
      onTouchCancel={() => { gesture.current = null }}
    >
      <div className="grid h-full grid-rows-[auto_minmax(0,1fr)]">
        <header ref={header} className="touch-none border-b border-slate-700 px-3 pt-2 pb-3 sm:px-5">
          <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-slate-500 sm:hidden" aria-hidden="true" />
          <div className="flex min-w-0 items-center justify-between gap-2">
            <h2 id="pdf-page-title" className="font-semibold wrap-anywhere">{title}</h2>
            <button type="button" className="secondary-button shrink-0 px-3" onClick={dismiss}>Закрыть</button>
          </div>
          {url && !error && (
            <div className="mt-2 flex items-center gap-2" role="group" aria-label="Масштаб страницы">
              <button type="button" className="secondary-button px-2" aria-label="Уменьшить масштаб" disabled={zoom <= fit}
                onClick={() => setZoom((value) => clampZoom(value - zoomStep))}>−</button>
              <output className="min-w-14 text-center tabular-nums">{zoom}%</output>
              <button type="button" className="secondary-button px-2" aria-label="Увеличить масштаб" disabled={zoom >= maxZoom}
                onClick={() => setZoom((value) => clampZoom(value + zoomStep))}>+</button>
            </div>
          )}
          {target.citation.excerpt && (
            <p className="mt-2 text-sm leading-snug wrap-anywhere">
              <mark className="bg-amber-200 text-slate-950">{target.citation.excerpt}</mark>
            </p>
          )}
        </header>
        <div ref={viewport} className="touch-pan-x touch-pan-y overflow-auto overscroll-contain bg-slate-900">
          {error ? <p role="alert" className="p-4 text-amber-200">{error}</p> : url ? (
            <img
              src={url}
              alt={`Страница руководства ${title}`}
              className="block h-auto max-w-none"
              style={{ width: `${zoom}%` }}
              draggable={false}
              onError={() => setImageFailed(true)}
            />
          ) : <p role="status" className="p-4">Загружаю страницу…</p>}
        </div>
      </div>
    </dialog>
  )
}
