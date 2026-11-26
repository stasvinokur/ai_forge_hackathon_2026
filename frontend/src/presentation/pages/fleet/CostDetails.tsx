import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router'
import { useFleetPriceChange } from '../../../application/costs'
import type { MechanicApi } from '../../../application/ports'
import { formatPriceSource, formatRubles, formatUnitPrice, parseFleetPrice } from '../../../domain/costs'
import type { CostPart, CostTicket, PartPrice, PurchaseLine } from '../../../domain/costs'
import { externalHttpLink } from '../../../domain/externalLink'
import { ticketReconciliationLabel } from '../../../domain/ticket'
import type { TicketState } from '../../../domain/ticket'
import { Button } from '../../components/Button'
import { Panel } from '../../components/Panel'
import { PartOfferSearch } from '../../components/PartOfferSearch'
import { Plate } from '../../components/Plate'
import { StatusPill } from '../../components/StatusPill'
import { DelayCostComparison } from './DelayCostComparison'
import { fleetLink } from './fleetStyles'

const stateLabels: Record<TicketState, string> = {
  draft: 'Черновик',
  approved: 'Подтверждена',
  sending: 'Отправляется',
  created: 'Создана в ТОиР',
  failed: 'Ошибка отправки',
  unknown: 'Статус отправки неизвестен',
}

const sourceColors: Record<PartPrice['source'], string> = {
  fleet: 'bg-info-bg text-info-text',
  eis: 'bg-ok-bg text-ok-text',
  eis_analog: 'bg-ok-bg text-ok-text',
  eis_reference: 'bg-warn-bg text-warn-text',
  none: 'bg-line-soft text-text-2',
}

const contractDate = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeZone: 'UTC' })

export function PriceSourceBadge({ price }: { price: PartPrice | PurchaseLine }) {
  const label = formatPriceSource(price.source, price)
  const className = `w-fit max-w-full rounded-lg px-2.5 py-1 text-xs font-extrabold wrap-anywhere ${sourceColors[price.source]}`
  const href = price.source === 'fleet' && price.fleet_source === 'internet' && externalHttpLink(price.source_url)
  return href ? (
    <a className={`${className} inline-flex min-h-11 min-w-11 items-center underline underline-offset-4`}
      href={href} target="_blank" rel="noopener noreferrer nofollow">{label}</a>
  ) : <span className={`${className} inline-block`}>{label}</span>
}

function EvidenceContracts({ contracts }: { contracts: PartPrice['contracts'] }) {
  return (
    <details className="text-sm">
      <summary className={`min-h-11 w-fit cursor-pointer content-center ${fleetLink}`}>Контракты ЕИС</summary>
      <ul className="grid gap-2 pt-1">
        {contracts.map((contract) => {
          const href = externalHttpLink(contract.eis_url)
          return (
            <li key={contract.contract_no} className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl bg-panel px-3 py-2">
              <span className="font-mono font-bold">{formatRubles(contract.unit_price)}</span>
              <time dateTime={contract.signed_at}>{contractDate.format(new Date(contract.signed_at))}</time>
              <span className="text-muted">{contract.region}</span>
              {href && (
                <a className={`inline-flex min-h-11 min-w-11 items-center ${fleetLink}`} href={href} target="_blank" rel="noopener noreferrer">Карточка ЕИС</a>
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
    <form className="grid min-w-0 gap-3 rounded-xl border border-line bg-panel p-3" onSubmit={submit}>
      <fieldset className="grid min-w-0 gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]" disabled={change.isPending}>
        <label className="grid min-w-0 gap-1 text-sm">
          Цена, ₽
          <input className="field min-w-0 font-mono aria-invalid:border-danger" inputMode="decimal" autoFocus value={input} aria-invalid={invalid} onChange={(event) => {
            setInput(event.target.value)
            setInvalid(false)
          }} />
        </label>
        <label className="grid min-w-0 gap-1 text-sm">
          Поставщик (необязательно)
          <input className="field min-w-0" value={supplier} onChange={(event) => setSupplier(event.target.value)} />
        </label>
      </fieldset>
      {invalid && <p role="alert" className="text-sm text-danger-text">Введите цену больше нуля.</p>}
      {change.isError && (
        <p role="alert" className="text-sm text-danger-text">
          {change.variables?.price ? 'Не удалось сохранить цену парка.' : 'Не удалось сбросить цену парка.'}
        </p>
      )}
      <div className="flex flex-wrap gap-2 text-sm">
        <Button type="submit" disabled={change.isPending}>Сохранить</Button>
        {isFleetPrice && (
          <Button variant="outline" disabled={change.isPending}
            onClick={() => change.mutate({ designation: part.designation }, { onSuccess: close })}>
            Сбросить
          </Button>
        )}
        <Button variant="outline" disabled={change.isPending} onClick={close}>Отмена</Button>
      </div>
      {change.isPending && <p role="status" className="text-sm text-muted">Обновляем цену…</p>}
    </form>
  )
}

function PartRow({ api, part }: { api: MechanicApi; part: CostPart }) {
  const [editing, setEditing] = useState(false)
  const { price } = part
  return (
    <li className="grid min-w-0 content-start gap-3 rounded-2xl border border-line bg-inset p-3.5 wrap-anywhere sm:p-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <p className="leading-snug font-extrabold">{part.name}</p>
          <p className="mt-1 font-mono text-xs text-muted"><span>{part.designation}</span> × {part.qty}</p>
        </div>
        <dl className="flex min-w-0 flex-wrap gap-x-4 gap-y-1 text-sm">
          <div>
            <dt className="text-xs text-muted">За единицу</dt>
            <dd className="font-mono">{formatUnitPrice(price)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted">Сумма</dt>
            <dd className="font-mono font-bold">{formatRubles(part.line_total)}</dd>
          </div>
        </dl>
      </div>
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <PriceSourceBadge price={price} />
        {price.source === 'eis_reference' && price.reason && <p className="text-xs text-muted">{price.reason}</p>}
      </div>
      <div className="flex min-w-0 flex-wrap items-start gap-2 [&>div]:min-w-0 [&>div]:basis-full">
        {!editing && (
          <Button variant={price.source === 'none' ? 'primary' : 'outline'} onClick={() => setEditing(true)}>
            Своя цена
          </Button>
        )}
        <PartOfferSearch api={api} designation={part.designation} allowAccept />
      </div>
      {editing && <FleetPriceEditor api={api} part={part} close={() => setEditing(false)} />}
      {price.contracts.length > 0 && <EvidenceContracts contracts={price.contracts} />}
    </li>
  )
}

export function CostTicketCard({ api, ticket }: { api: MechanicApi; ticket: CostTicket }) {
  return (
    <Panel as="article" className="grid gap-4 wrap-anywhere">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Link aria-label={ticket.vehicle_id} className="inline-flex min-h-11 max-w-full items-center" to={`/fleet/${encodeURIComponent(ticket.vehicle_id)}`}>
              <Plate vehicleId={ticket.vehicle_id} />
            </Link>
            {ticket.ticket_id && <span className="rounded-lg bg-info-bg px-2 py-1 font-mono text-xs font-bold text-info-text">{ticket.ticket_id}</span>}
            <span className="font-mono text-xs text-text-2">{ticket.anomaly_type}</span>
          </h3>
          <p className="text-sm text-muted">
            {stateLabels[ticket.state]}{ticket.engine_model && ` · ${ticket.engine_model}`}
          </p>
          {ticket.state === 'unknown' && <StatusPill tone="warn">{ticketReconciliationLabel}</StatusPill>}
        </div>
        <p className="font-display text-lg font-semibold tabular-nums">{formatRubles(ticket.priced_count > 0 ? ticket.parts_rub : null)}</p>
      </header>
      <ul className="grid min-w-0 gap-3 lg:grid-cols-2">
        {ticket.parts.map((part) => <PartRow key={part.designation} api={api} part={part} />)}
      </ul>
      <DelayCostComparison ticket={ticket} />
    </Panel>
  )
}
