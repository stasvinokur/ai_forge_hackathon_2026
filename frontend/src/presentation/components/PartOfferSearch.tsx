import { useId, useState } from 'react'
import { useAcceptPartOffer } from '../../application/costs'
import { acceptPartOfferError, partOffersError, usePartOffers } from '../../application/partOffers'
import { PartOfferConflict } from '../../application/ports'
import type { MechanicApi, PartOfferAcceptance } from '../../application/ports'
import { formatExactRubles } from '../../domain/costs'
import { externalHttpLink } from '../../domain/externalLink'
import { formatEisBenchmark, formatOfferComparison, formatOfferPriceConflict } from '../../domain/partOffers'
import type { MarketOffers } from '../../domain/partOffers'

const cacheTime = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit' })

function OfferResults({ data, accept, acceptDisabled }: {
  data: MarketOffers
  accept?: (offer: PartOfferAcceptance) => void
  acceptDisabled: boolean
}) {
  const { eis, cached_at, notice } = data
  const offers = data.offers.slice(0, 5).flatMap((offer) => {
    const href = externalHttpLink(offer.url)
    return href ? [{ ...offer, href, comparison: formatOfferComparison(eis, offer.delta_percent) }] : []
  })
  const benchmark = offers.some(({ comparison }) => comparison) ? undefined : formatEisBenchmark(eis)

  return (
    <>
      {benchmark && <p>{benchmark}</p>}
      {notice && <p role="status">Поиск предложений сейчас недоступен</p>}
      {!notice && offers.length === 0 && <p>Предложений не найдено.</p>}
      {cached_at && <time className="text-slate-300" dateTime={cached_at}>Обновлено {cacheTime.format(new Date(cached_at))}</time>}
      <p className="text-amber-200">Найдено в интернете, не проверено. Цены и наличие уточняйте у продавца</p>
      {offers.length > 0 && (
        <ul className="grid min-w-0 gap-2">
          {offers.map(({ title, domain, snippet, url, href, price_rub, comparison }) => (
            <li key={url} className="grid min-w-0 gap-1 border-t border-slate-700 pt-2">
              <p className="font-semibold">{title || domain}</p>
              <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
                <span className="text-slate-300">{domain}</span>
                <span className="font-medium tabular-nums">{price_rub === null ? 'цена не указана' : formatExactRubles(price_rub)}</span>
              </div>
              {comparison && <p className="text-slate-200">{comparison}</p>}
              {snippet && <p className="line-clamp-2 text-slate-300">{snippet}</p>}
              <div className="mt-1 flex min-w-0 flex-wrap gap-2">
                <a className="secondary-button inline-flex max-w-full items-center" href={href}
                  target="_blank" rel="noopener noreferrer nofollow">Открыть у продавца</a>
                {accept && price_rub !== null && (
                  <button type="button" className="secondary-button max-w-full" disabled={acceptDisabled}
                    onClick={() => accept({ url, price_rub })}>
                    Принять как цену парка
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export function PartOfferSearch({ api, designation, allowAccept = false }: {
  api: MechanicApi
  designation: string
  allowAccept?: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  const resultsId = useId()
  const offers = usePartOffers(api, designation, expanded)
  const accept = useAcceptPartOffer(api, designation)
  const attemptedOffer = accept.variables
  const currentPrice = accept.error instanceof PartOfferConflict ? accept.error.currentPrice : undefined
  const searchLabel = allowAccept ? 'Найти предложения' : 'Где купить'

  function retrySearch() {
    accept.reset()
    void offers.refetch()
  }

  return (
    <>
      <button type="button" className="secondary-button w-fit max-w-full text-sm" aria-expanded={expanded}
        aria-controls={resultsId} onClick={() => setExpanded(!expanded)}>{searchLabel}</button>
      <div id={resultsId} hidden={!expanded}>
        {expanded && (
          <div className="grid min-w-0 gap-2 rounded-lg border border-slate-700 bg-slate-900/50 p-3 text-sm wrap-anywhere">
            {offers.isFetching && <p role="status">Ищем предложения…</p>}
            {offers.isError && <p role="alert" className="text-red-200">{partOffersError(offers.error)}</p>}
            {offers.data && <OfferResults data={offers.data} accept={allowAccept ? accept.mutate : undefined}
              acceptDisabled={accept.isPending || offers.isFetching || offers.isError || currentPrice !== undefined} />}
            {accept.isPending && <p role="status">Сохраняем цену парка…</p>}
            {accept.isSuccess && <p role="status" className="text-emerald-200">Цена парка сохранена.</p>}
            {currentPrice !== undefined && attemptedOffer && (
              <div className="grid gap-2">
                <p role="alert" className="text-amber-200">{formatOfferPriceConflict(attemptedOffer.price_rub, currentPrice)}</p>
                {currentPrice !== null && (
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="primary-button" disabled={offers.isFetching || offers.isError}
                      onClick={() => accept.mutate({ ...attemptedOffer, price_rub: currentPrice })}>
                      Принять {formatExactRubles(currentPrice)}
                    </button>
                    <button type="button" className="secondary-button" onClick={accept.reset}>Отмена</button>
                  </div>
                )}
              </div>
            )}
            {accept.isError && currentPrice === undefined && <p role="alert" className="text-red-200">{acceptPartOfferError(accept.error)}</p>}
            {(offers.isError || offers.data?.notice || (accept.isError && currentPrice == null)) && (
              <button type="button" className="secondary-button w-fit max-w-full" disabled={accept.isPending || offers.isFetching}
                onClick={retrySearch}>Повторить поиск</button>
            )}
          </div>
        )}
      </div>
    </>
  )
}
