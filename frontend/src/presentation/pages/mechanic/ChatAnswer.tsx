import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import type { AgentAnswer } from '../../../domain/agent'
import { answerStatusView } from '../../../domain/answerStatus'
import { citationTarget, presentAnswer, textBlocks } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'
import { splitChatQuantities } from '../../../domain/chatQuantities'
import { IconShield } from '../../components/icons'
import { SectionLabel } from '../../components/SectionLabel'
import { StatusPill } from '../../components/StatusPill'
import { CitationChip, SourceChips } from './CitationChip'

const badgeTones = {
  green: 'border-ok-line bg-ok-bg text-ok-text',
  yellow: 'border-warn-line bg-warn-bg text-warn-text',
  orange: 'border-danger-line bg-danger-deep text-danger-text',
  grey: 'border-line bg-line-soft text-text-2',
}

function AnswerStatusBadge({ status, hasCitations, hasNearest }: {
  status: AgentAnswer['status']
  hasCitations: boolean
  hasNearest: boolean
}) {
  const hintId = useId()
  const [expanded, setExpanded] = useState(false)
  const view = answerStatusView(status, { hasCitations, hasNearest })
  if (!view) return null
  const tone = status === 'answered' && !hasCitations ? 'border-info-line bg-info-bg text-info-text' : badgeTones[view.tone]

  return (
    <div className="grid min-w-0 justify-items-start gap-2">
      <button
        type="button"
        className={`inline-flex min-h-11 max-w-full cursor-pointer items-center gap-2 rounded-full border px-3 py-2 text-left text-sm leading-tight font-extrabold wrap-anywhere ${tone}`}
        aria-expanded={expanded}
        aria-controls={hintId}
        onClick={() => setExpanded((value) => !value)}
      >
        <IconShield size={18} className="shrink-0" />
        <span>{view.label}</span>
        <span className="shrink-0" aria-hidden="true">{expanded ? '−' : '+'}</span>
      </button>
      <p id={hintId} hidden={!expanded} className="text-sm text-text-2">{view.hint}</p>
    </div>
  )
}

function QuantityText({ text }: { text: string }) {
  return splitChatQuantities(text).map((part, index) => part.quantity
    ? <span key={index} className="rounded-md bg-warn-bg px-1.5 py-0.5 font-mono font-bold text-warn-text">{part.text}</span>
    : part.text)
}

function AnswerStep({ number, text, children }: { number: number; text: string; children?: ReactNode }) {
  return (
    <li value={number} className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] items-start gap-2.5 rounded-2xl bg-inset p-3">
      <span aria-hidden="true" className="grid min-h-7 min-w-7 place-items-center rounded-lg bg-line-soft px-1 font-display text-xs font-bold text-accent">{number}</span>
      <div className="grid min-w-0 gap-2">
        <p className="whitespace-pre-line"><QuantityText text={text} /></p>
        {children}
      </div>
    </li>
  )
}

export function ChatText({ text, checklist }: { text: string; checklist?: boolean }) {
  return (
    <div className="grid min-w-0 gap-2 wrap-anywhere">
      {textBlocks(text, checklist).map((block, index) => {
        if (block.kind === 'text') return <p key={index} className="whitespace-pre-line"><QuantityText text={block.text} /></p>
        if (block.kind === 'unordered') return (
          <ul key={index} className="list-disc space-y-1 pl-5">
            {block.items.map(({ text }, index) => <li key={index}><QuantityText text={text} /></li>)}
          </ul>
        )
        let stepNumber = 0
        return (
          <ol key={index} role="list" className="grid gap-2">
            {block.items.map(({ number, text }, index) => {
              stepNumber = number ?? stepNumber + 1
              return <AnswerStep key={index} number={stepNumber} text={text} />
            })}
          </ol>
        )
      })}
    </div>
  )
}

export function ChatAnswer({ answer, engine, open }: {
  answer: AgentAnswer
  engine: string
  open: (target: CitationTarget) => void
}) {
  const { direct, refusal, details, sources, limitations } = presentAnswer(answer, engine)
  const contact = answer.manufacturer_contact
  const hasCitations = sources.length > 0 || details.some(({ content }) =>
    typeof content !== 'string' && content.steps.some(({ citations }) => citations.length > 0))
  const nearest = answer.status === 'not_found' ? (answer.nearest ?? []).slice(0, 3) : []
  const hasNearest = nearest.length > 0
  return (
    <>
      {answer.source === 'vehicle_memory'
        ? <StatusPill tone="info">Из истории общения по машине</StatusPill>
        : <AnswerStatusBadge status={answer.status} hasCitations={hasCitations} hasNearest={hasNearest} />}
      {refusal && <p role="status" className="rounded-xl border border-warn-line bg-warn-bg px-3 py-2 text-warn-text">{refusal}</p>}
      {direct && <ChatText text={direct} />}
      {details.map(({ title, content, checklist }) => (
        <section key={title} className="grid min-w-0 gap-1.5">
          <SectionLabel as="h3">{title}</SectionLabel>
          {typeof content === 'string' ? <ChatText text={content} checklist={checklist} /> : (
            <ol role="list" className="grid gap-2">
              {content.steps.map(({ text, citations }, index) => (
                <AnswerStep key={index} number={index + 1} text={text}>
                  {citations.length > 0 && (
                    <div className="flex min-w-0 flex-wrap gap-2">
                      {citations.map((citation) => (
                        <CitationChip
                          key={citation.chunk_id}
                          target={citationTarget(citation)}
                          open={open}
                        />
                      ))}
                    </div>
                  )}
                </AnswerStep>
              ))}
            </ol>
          )}
        </section>
      ))}
      {!!answer.norms_conflict?.length && (
        <table className="w-full table-fixed rounded-xl bg-inset text-left text-xs wrap-anywhere sm:text-sm">
          <caption className="mb-2 text-left font-extrabold text-danger-text">Расхождение нормативов</caption>
          <thead className="bg-line-soft text-text-2">
            <tr>
              <th scope="col" className="px-1.5 py-2">Значение</th>
              <th scope="col" className="px-1.5 py-2">Документ</th>
              <th scope="col" className="w-[20%] px-1.5 py-2">Страница</th>
              <th scope="col" className="px-1.5 py-2">Условие</th>
            </tr>
          </thead>
          <tbody>
            {answer.norms_conflict.map(({ value, unit, designation, pdf_page, condition }, index) => (
              <tr key={index} className="border-b border-line align-top last:border-0">
                <td className="px-1.5 py-2 font-mono font-bold text-warn-text">{value} {unit}</td>
                <td className="px-1.5 py-2">{designation}</td>
                <td className="px-1.5 py-2 font-mono text-accent-hover">{pdf_page}</td>
                <td className="px-1.5 py-2 text-text-2">{condition}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {sources.length > 0 && (
        <section className="grid min-w-0 gap-1.5">
          {answer.kind === 'diagnostic' && <SectionLabel as="h3">Источники</SectionLabel>}
          <SourceChips targets={sources} open={open} />
        </section>
      )}
      {limitations && (
        <section className="grid min-w-0 gap-1.5 rounded-2xl border border-dashed border-muted/55 p-3 text-sm text-text-2">
          <h3 className="font-bold text-text">Ограничения</h3>
          <ChatText text={limitations} />
        </section>
      )}
      {contact && (
        <section className="grid min-w-0 justify-items-start gap-1.5 wrap-anywhere">
          <SectionLabel as="h3">Контакт производителя</SectionLabel>
          <p className="text-sm font-bold">{contact.organization}</p>
          <blockquote className="text-sm text-text-2">{contact.quote}</blockquote>
          <CitationChip target={citationTarget(contact.citation, contact.quote)} open={open} />
        </section>
      )}
      {hasNearest && (
        <section className="grid min-w-0 gap-2 rounded-2xl border border-warn-line bg-inset p-3 wrap-anywhere">
          <h3 className="font-extrabold text-warn-text">Ближайшее, что есть в руководстве</h3>
          <p className="text-sm text-muted">Это не ответ на вопрос, а близкие разделы</p>
          <ul className="grid min-w-0 gap-3">
            {nearest.map((fragment, index) => (
              <li key={index} className="grid min-w-0 justify-items-start gap-1.5 border-t border-line-soft pt-2">
                <CitationChip target={citationTarget(fragment)} open={open} />
                <p className="line-clamp-2 text-sm text-text-2">{fragment.excerpt}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
      {answer.parts_search_notice && (
        <p role="status" className="text-sm text-muted">{answer.parts_search_notice}</p>
      )}
    </>
  )
}
