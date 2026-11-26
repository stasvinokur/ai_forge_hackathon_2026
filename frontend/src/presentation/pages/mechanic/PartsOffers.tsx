import type { PartsOffers as Offers } from '../../../domain/agent'

function offerLink(value: string) {
  try {
    const url = new URL(value)
    if ((url.protocol === 'https:' || url.protocol === 'http:') && !url.username && !url.password) {
      return url.href
    }
  } catch {
    // Пропускаем некорректную ссылку.
  }
}

export function PartsOffers({ designation, offers }: Offers) {
  const links = offers.flatMap((offer) => {
    const href = offerLink(offer.url)
    return href ? [{ ...offer, href }] : []
  })
  return (
    <section className="grid min-w-0 gap-2 rounded-lg border border-slate-700 p-3">
      <h3 className="font-semibold">Где найти: {designation}</h3>
      {links.length ? (
        <>
          <p className="text-sm text-slate-300">Найдено в интернете, не проверено. Цены и наличие уточняйте у продавца</p>
          <ul className="grid gap-2">
            {links.map(({ title, href, domain, snippet, url }) => (
              <li key={url} className="min-w-0 border-t border-slate-700 pt-2">
                <a href={href} target="_blank" rel="noopener noreferrer" className="font-medium text-sky-300 underline">
                  {title || domain}
                </a>
                {title && <p className="text-xs text-slate-300">{domain}</p>}
                {snippet && <p className="whitespace-pre-line text-sm text-slate-200">{snippet}</p>}
              </li>
            ))}
          </ul>
        </>
      ) : <p className="text-sm text-slate-300">Предложений не найдено.</p>}
    </section>
  )
}
