import { useEffect, useRef, useState } from 'react'
import type { TouchEvent } from 'react'
import { usePdfPage } from '../../../application/pdfPage'
import type { MechanicApi } from '../../../application/ports'
import { formatCitation } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'
import { adjacentPdfPage, highlightNotice } from '../../../domain/pdfPage'
import { Button } from '../../components/Button'
import { IconBack, IconClose, IconDoc } from '../../components/icons'

const fit = 100
const maxZoom = 300
const zoomStep = 25

type Point = { clientX: number; clientY: number }
type Gesture =
  | { kind: 'pinch'; distance: number; zoom: number }
  | { kind: 'swipe'; start: Point; canTurn: boolean; canDismiss: boolean }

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
  const [pdfPage, setPdfPage] = useState(target.citation.pdf_page)
  const [showExcerpt, setShowExcerpt] = useState(false)
  const [zoom, setZoom] = useState(fit)
  const [imageFailed, setImageFailed] = useState(false)
  const neighboring = pdfPage !== target.citation.pdf_page
  const citation = { ...target.citation, pdf_page: pdfPage }
  const { excerpt, highlight } = target
  const page = usePdfPage(api, { citation, highlight: neighboring ? undefined : highlight }, neighboring)
  const title = formatCitation(citation)
  const excerptSource = neighboring
    ? `${target.citation.designation}, выдержка со стр. ${target.citation.pdf_page}`
    : title
  const image = page && 'url' in page ? page : undefined
  const failure = page && 'error' in page ? page : undefined
  const error = failure?.error ?? (imageFailed ? 'Не удалось открыть изображение страницы.' : undefined)
  const notice = highlightNotice(image?.highlightStatus, Boolean(excerpt))
  const previous = adjacentPdfPage(pdfPage, -1)
  const next = failure?.outOfRange && pdfPage > target.citation.pdf_page ? undefined : adjacentPdfPage(pdfPage, 1)

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  function dismiss() {
    dialog.current?.close()
    close()
  }

  function goTo(pageNumber: number | undefined) {
    if (pageNumber === undefined) return
    setPdfPage(pageNumber)
    setShowExcerpt(false)
    setZoom(fit)
    setImageFailed(false)
    if (viewport.current) {
      viewport.current.scrollTop = 0
      viewport.current.scrollLeft = 0
    }
  }

  function startGesture(event: TouchEvent<HTMLDialogElement>) {
    const [first, second] = Array.from(event.touches)
    const touched = event.target as HTMLElement
    const inHeader = header.current?.contains(touched)
    const inViewport = viewport.current?.contains(touched)
    if (first && second && image && !error && !showExcerpt && inViewport) {
      gesture.current = { kind: 'pinch', distance: distance(first, second), zoom }
      return
    }
    gesture.current = null
    if (!first || second || touched.closest('button')) return
    const canTurn = !!inHeader || (!!inViewport && !showExcerpt && zoom === fit)
    const canDismiss = !!inHeader || (!!inViewport && (showExcerpt || zoom === fit) && viewport.current?.scrollTop === 0)
    if (canTurn || canDismiss) {
      gesture.current = { kind: 'swipe', start: { clientX: first.clientX, clientY: first.clientY }, canTurn, canDismiss }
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
    const dx = end.clientX - current.start.clientX
    const dy = end.clientY - current.start.clientY
    if (current.canDismiss && dy > 64 && dy > Math.abs(dx)) dismiss()
    if (current.canTurn && Math.abs(dx) > 64 && Math.abs(dx) > Math.abs(dy)) goTo(dx < 0 ? next : previous)
  }

  return (
    <dialog
      ref={dialog}
      aria-labelledby="pdf-page-title"
      className="fixed inset-x-0 top-auto bottom-0 m-0 h-[90dvh] max-h-none w-full max-w-none overflow-hidden rounded-t-3xl border border-line bg-bg-deep text-text backdrop:bg-bg-deep/80 sm:inset-0 sm:m-auto sm:h-[88dvh] sm:w-[min(90vw,60rem)] sm:rounded-3xl"
      onCancel={(event) => { event.preventDefault(); dismiss() }}
      onTouchStart={startGesture}
      onTouchMove={moveGesture}
      onTouchEnd={finishGesture}
      onTouchCancel={() => { gesture.current = null }}
    >
      <div className="grid h-full grid-rows-[auto_minmax(0,1fr)]">
        <header ref={header} className="touch-none border-b border-line bg-panel px-3 pt-2 pb-3 sm:px-5">
          <div className="mx-auto mb-2 h-1 w-10 rounded-full bg-muted sm:hidden" aria-hidden="true" />
          <div className="flex min-w-0 items-center justify-between gap-2">
            <h2 id="pdf-page-title" className="flex min-w-0 items-center gap-2 font-mono text-sm font-bold wrap-anywhere">
              <IconDoc className="shrink-0 text-accent" /><span className="min-w-0">{title}</span>
            </h2>
            <Button variant="outline" className="shrink-0" onClick={dismiss}><IconClose size={16} /> Закрыть</Button>
          </div>
          <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label="Соседние страницы">
            {previous !== undefined && (
              <Button aria-label={`‹ стр. ${previous}`} onClick={() => goTo(previous)}><IconBack size={16} /> стр. {previous}</Button>
            )}
            {next !== undefined && (
              <Button className="ml-auto" aria-label={`стр. ${next} ›`} onClick={() => goTo(next)}>стр. {next} <IconBack size={16} className="rotate-180" /></Button>
            )}
          </div>
          {excerpt && (
            <div className="mt-2 grid grid-cols-2 gap-2" role="group" aria-label="Вид первоисточника">
              <Button variant="outline" className="px-2 aria-pressed:border-accent aria-pressed:bg-warn-bg aria-pressed:text-warn-text"
                aria-pressed={!showExcerpt} onClick={() => setShowExcerpt(false)}>Страница PDF</Button>
              <Button variant="outline" className="min-w-0 px-2 wrap-anywhere aria-pressed:border-accent aria-pressed:bg-warn-bg aria-pressed:text-warn-text"
                aria-pressed={showExcerpt} onClick={() => setShowExcerpt(true)}>Текст фрагмента · {excerptSource}</Button>
            </div>
          )}
          {image && !error && !showExcerpt && (
            <div className="mt-2 flex items-center gap-2" role="group" aria-label="Масштаб страницы">
              <Button variant="outline" className="px-2" aria-label="Уменьшить масштаб" disabled={zoom <= fit}
                onClick={() => setZoom((value) => clampZoom(value - zoomStep))}>−</Button>
              <output className="min-w-14 text-center font-mono">{zoom}%</output>
              <Button variant="outline" className="px-2" aria-label="Увеличить масштаб" disabled={zoom >= maxZoom}
                onClick={() => setZoom((value) => clampZoom(value + zoomStep))}>+</Button>
            </div>
          )}
          {notice && <p role="status" className="mt-2 rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn-text">{notice}</p>}
        </header>
        <div ref={viewport} className={`touch-pan-y overflow-auto overscroll-contain bg-panel-2 ${!showExcerpt && zoom > fit ? 'touch-pan-x' : ''}`}>
          {showExcerpt && excerpt ? (
            <p className="p-4 leading-relaxed whitespace-pre-wrap wrap-anywhere">
              <mark className="bg-accent-hover text-accent-ink">{excerpt}</mark>
            </p>
          ) : error ? <p role="alert" className="p-4 text-warn-text">{error}</p> : image ? (
            <img
              src={image.url}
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
