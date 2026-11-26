import { useId, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { useFleetPriceChange } from '../../../application/costs'
import type { MechanicApi } from '../../../application/ports'
import { formatFailureEvidence, formatPlannedRepair, formatPriceSource, formatRubles, formatUnitPrice, parseFleetPrice } from '../../../domain/costs'
import type { CostPart, CostTicket, PartPrice, PurchaseLine } from '../../../domain/costs'
import { externalHttpLink } from '../../../domain/externalLink'
import type { TicketState } from '../../../domain/ticket'
import { PartOfferSearch } from '../../components/PartOfferSearch'

const stateLabels: Record<TicketState, string> = {
  draft: 'Черновик',
  approved: 'Подтверждена',
  sending: 'Отправляется',
  created: 'Создана в ТОиР',
  failed: 'Ошибка отправки',
  unknown: 'Статус отправки неизвестен',
}

const sourceColors: Record<PartPrice['source'], string> = {
  fleet: 'bg-sky-950 text-sky-200',
  eis: 'bg-emerald-950 text-emerald-200',
  eis_analog: 'bg-emerald-950 text-emerald-200',
  eis_reference: 'bg-amber-950 text-amber-200',
  none: 'bg-slate-700 text-slate-200',
}

const contractDate = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeZone: 'UTC' })
const linkClass = 'text-sky-200 underline underline-offset-4 hover:text-sky-100'

function contractLink(value: string) {
  try {
    const url = new URL(value)
    if (url.protocol === 'https:' || url.protocol === 'http:') return url.href
  } catch {
    return undefined
  }
}

export function PriceSourceBadge({ price }: { price: PartPrice | PurchaseLine }) {
  const label = formatPriceSource(price.source, price)
  const className = `w-fit max-w-full rounded-md px-2 py-1 text-sm font-medium ${sourceColors[price.source]}`
  const href = price.source === 'fleet' && price.fleet_source === 'internet' && externalHttpLink(price.source_url)
  return href ? (
    <a className={`${className} inline-flex min-h-11 min-w-11 items-center underline underline-offset-4`}
      href={href} target="_blank" rel="noopener noreferrer nofollow">{label}</a>
  ) : <span className={`${className} inline-block`}>{label}</span>
}

function EvidenceContracts({ contracts }: { contracts: PartPrice['contracts'] }) {
  return (
    <details className="text-sm">
      <summary className={`w-fit cursor-pointer py-2 ${linkClass}`}>Контракты ЕИС</summary>
      <ul className="grid gap-2 pt-1">
        {contracts.map((contract) => {
          const href = contractLink(contract.eis_url)
          return (
            <li key={contract.contract_no} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 rounded-lg bg-slate-900/70 px-3 py-2">
              <span className="font-semibold tabular-nums">{formatRubles(contract.unit_price)}</span>
              <time dateTime={contract.signed_at}>{contractDate.format(new Date(contract.signed_at))}</time>
              <span className="text-slate-300">{contract.region}</span>
              {href && (
                <a className={linkClass} href={href} target="_blank" rel="noopener noreferrer">Карточка ЕИС</a>
              )}
            </li>
          )
        })}
      </ul>
    </details>
  )
}

function FleetPriceEditor({ api, part, close }: { api: MechanicApi; part: CostPart; close: () => void }) {
  const isFleetPrice = part.price.source === 'fleet'
  const [input, setInput] = useState(isFleetPrice ? String(part.price.unit_price ?? '').replace('.', ',') : '')
  const [supplier, setSupplier] = useState('')
  const [invalid, setInvalid] = useState(false)
  const change = useFleetPriceChange(api)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (change.isPending) return
    const price = parseFleetPrice(input)
    setInvalid(price === null)
    if (price === null) return
    change.mutate({
      designation: part.designation,
      price: { price_rub: price, supplier: supplier.trim() || undefined, source: 'fleet' },
    }, { onSuccess: close })
  }

  return (
    <form className="grid gap-3 rounded-lg border border-slate-600 bg-slate-900/50 p-3" onSubmit={submit}>
      <fieldset className="grid min-w-0 gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]" disabled={change.isPending}>
        <label className="grid min-w-0 gap-1 text-sm">
          Цена, ₽
          <input className="field" inputMode="decimal" autoFocus value={input} aria-invalid={invalid} onChange={(event) => {
            setInput(event.target.value)
            setInvalid(false)
          }} />
        </label>
        <label className="grid min-w-0 gap-1 text-sm">
          Поставщик (необязательно)
          <input className="field" value={supplier} onChange={(event) => setSupplier(event.target.value)} />
        </label>
      </fieldset>
      {invalid && <p role="alert" className="text-sm text-red-200">Введите цену больше нуля.</p>}
      {change.isError && (
        <p role="alert" className="text-sm text-red-200">
          {change.variables?.price ? 'Не удалось сохранить цену парка.' : 'Не удалось сбросить цену парка.'}
        </p>
      )}
      <div className="flex flex-wrap gap-2 text-sm">
        <button type="submit" className="primary-button" disabled={change.isPending}>Сохранить</button>
        {isFleetPrice && (
          <button type="button" className="secondary-button" disabled={change.isPending}
            onClick={() => change.mutate({ designation: part.designation }, { onSuccess: close })}>
            Сбросить
          </button>
        )}
        <button type="button" className="secondary-button" disabled={change.isPending} onClick={close}>Отмена</button>
      </div>
      {change.isPending && <p role="status" className="text-sm text-slate-300">Обновляем цену…</p>}
    </form>
  )
}

function PartRow({ api, part }: { api: MechanicApi; part: CostPart }) {
  const [editing, setEditing] = useState(false)
  const { price } = part
  return (
    <li className="grid min-w-0 gap-2 rounded-xl border border-slate-700 bg-slate-900/40 p-3 wrap-anywhere">
      <div className="grid items-start gap-3 md:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1.4fr)_auto]">
        <div>
          <p className="flex flex-wrap gap-x-2 font-semibold">
            {part.name} <span className="text-slate-300">× {part.qty}</span>
          </p>
          <p className="font-mono text-sm text-slate-300">{part.designation}</p>
        </div>
        <dl className="flex flex-wrap gap-x-4 gap-y-1 text-sm tabular-nums">
          <div>
            <dt className="text-slate-300">За единицу</dt>
            <dd>{formatUnitPrice(price)}</dd>
          </div>
          <div>
            <dt className="text-slate-300">Сумма</dt>
            <dd className="font-semibold">{formatRubles(part.line_total)}</dd>
          </div>
        </dl>
        <div className="grid min-w-0 gap-1">
          <PriceSourceBadge price={price} />
          {price.source === 'eis_reference' && price.reason && <p className="text-sm text-slate-300">{price.reason}</p>}
        </div>
        {!editing && (
          <button type="button" className="secondary-button w-fit text-sm" onClick={() => setEditing(true)}>
            Своя цена
          </button>
        )}
      </div>
      {editing && <FleetPriceEditor api={api} part={part} close={() => setEditing(false)} />}
      {price.contracts.length > 0 && <EvidenceContracts contracts={price.contracts} />}
      <PartOfferSearch api={api} designation={part.designation} allowAccept />
    </li>
  )
}

function DelayCostDetails({ ticket }: { ticket: CostTicket }) {
  const titleId = useId()
  const delayCost = ticket.delay_cost
  if (!delayCost?.failure) return null
  const { basis, failed_node, failure, note } = delayCost

  const contracts = failure.contracts.flatMap(({ contract_no, eis_url }) => {
    const href = externalHttpLink(eis_url)
    return href ? [{ number: contract_no, href }] : []
  }).slice(0, 3)

  return (
    <section aria-labelledby={titleId} className="grid min-w-0 gap-3 rounded-xl border border-slate-700 bg-slate-900/40 p-3 wrap-anywhere">
      <h4 id={titleId} className="font-semibold">Цена промедления</h4>
      <dl className="grid gap-3 sm:grid-cols-2">
        <div className="min-w-0 rounded-lg bg-slate-800/70 p-3">
          <dt className="font-medium">Плановый ремонт сейчас</dt>
          <dd className="mt-1 text-sm tabular-nums">{formatPlannedRepair(delayCost, ticket)}</dd>
        </div>
        <div className="min-w-0 rounded-lg bg-amber-950/45 p-3">
          <dt className="font-medium">При отказе узла ({failed_node})</dt>
          <dd className="mt-1 font-semibold text-amber-200 tabular-nums">≈ {formatRubles(failure.median)}</dd>
          <dd className="mt-1 text-sm text-slate-300 tabular-nums">{formatFailureEvidence(failure)}</dd>
          {failure.n < 3 && <dd className="mt-1 text-sm text-amber-200">мало данных</dd>}
        </div>
      </dl>
      <p className="text-sm text-slate-300">{basis}</p>
      {contracts.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 text-sm">
          {contracts.map(({ number, href }) => (
            <li key={number} className="min-w-0">
              <a className={`${linkClass} inline-flex min-h-11 items-center`} href={href} target="_blank" rel="noopener noreferrer">
                Контракт ЕИС № {number}
              </a>
            </li>
          ))}
        </ul>
      )}
      <p className="text-sm text-slate-300">{note}</p>
    </section>
  )
}

export function CostTicketCard({ api, ticket }: { api: MechanicApi; ticket: CostTicket }) {
  return (
    <article className="panel grid gap-3 wrap-anywhere">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="flex flex-wrap items-baseline gap-x-3 text-lg font-semibold">
            <Link className={linkClass} to={`/fleet/${encodeURIComponent(ticket.vehicle_id)}`}>{ticket.vehicle_id}</Link>
            <span className="font-mono text-base">{ticket.anomaly_type}</span>
          </h3>
          <p className="text-sm text-slate-300">
            {stateLabels[ticket.state]}{ticket.ticket_id && ` · ${ticket.ticket_id}`}{ticket.engine_model && ` · ${ticket.engine_model}`}
          </p>
        </div>
        <p className="font-semibold tabular-nums">{formatRubles(ticket.priced_count > 0 ? ticket.parts_rub : null)}</p>
      </header>
      <ul className="grid gap-2">
        {ticket.parts.map((part) => <PartRow key={part.designation} api={api} part={part} />)}
      </ul>
      <DelayCostDetails ticket={ticket} />
    </article>
  )
}
