import type { PartsOffers as Offers } from '../../../domain/agent'
import { externalHttpLink } from '../../../domain/externalLink'

export function PartsOffers({ designation, offers }: Offers) {
  const links = offers.flatMap((offer) => {
    const href = externalHttpLink(offer.url)
    return href ? [{ ...offer, href }] : []
  })
  return (
    <section className="grid min-w-0 gap-2 rounded-lg border border-line p-3">
      <h3 className="font-semibold">Где найти: {designation}</h3>
      {links.length ? (
        <>
          <p className="text-sm text-muted">Найдено в интернете, не проверено. Цены и наличие уточняйте у продавца</p>
          <ul className="grid gap-2">
            {links.map(({ title, href, domain, snippet, url }) => (
              <li key={url} className="min-w-0 border-t border-line pt-2">
                <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 min-w-11 items-center font-bold text-accent-hover underline">
                  {title || domain}
                </a>
                {title && <p className="text-xs text-muted">{domain}</p>}
                {snippet && <p className="whitespace-pre-line text-sm text-text-2">{snippet}</p>}
              </li>
            ))}
          </ul>
        </>
      ) : <p className="text-sm text-muted">Предложений не найдено.</p>}
    </section>
  )
}
