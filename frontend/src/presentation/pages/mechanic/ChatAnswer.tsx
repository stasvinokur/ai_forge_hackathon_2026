import type { AgentAnswer } from '../../../domain/agent'
import { presentAnswer, textBlocks } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'
import { CitationChip, SourceChips } from './CitationChip'

export function ChatText({ text, checklist }: { text: string; checklist?: boolean }) {
  return (
    <div className="grid min-w-0 gap-2 wrap-anywhere">
      {textBlocks(text, checklist).map((block, index) => {
        if (block.kind === 'text') return <p key={index} className="whitespace-pre-line">{block.text}</p>
        if (block.kind === 'unordered') return (
          <ul key={index} className="list-disc space-y-1 pl-5">
            {block.items.map(({ text }, index) => <li key={index}>{text}</li>)}
          </ul>
        )
        return (
          <ol key={index} className="list-decimal space-y-2 pl-6 marker:font-semibold marker:text-slate-300">
            {block.items.map(({ number, text }, index) => (
              <li key={index} value={number} className="pl-0.5">
                <p>{text}</p>
              </li>
            ))}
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
  const { direct, refusal, details, sources, highlight, limitations } = presentAnswer(answer, engine)
  return (
    <>
      {refusal && <p role="status" className="rounded-lg border border-amber-700 bg-amber-950/55 px-3 py-2 text-amber-100">{refusal}</p>}
      {direct && <ChatText text={direct} />}
      {details.map(({ title, content, checklist }) => (
        <section key={title} className="grid min-w-0 gap-1.5">
          <h3 className="font-semibold">{title}</h3>
          {typeof content === 'string' ? <ChatText text={content} checklist={checklist} /> : (
            <ol className="list-decimal space-y-2 pl-6 marker:font-semibold marker:text-slate-300">
              {content.steps.map(({ text, citations }, index) => (
                <li key={index} className="pl-0.5">
                  <p className="whitespace-pre-line">{text}</p>
                  {citations.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-2">
                      {citations.map((citation) => (
                        <CitationChip
                          key={citation.chunk_id}
                          target={{ citation, highlight: citation.excerpt }}
                          open={open}
                        />
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>
      ))}
      {!!answer.norms_conflict?.length && (
        <table className="w-full table-fixed border-collapse text-left text-sm wrap-anywhere">
          <caption className="mb-2 text-left font-semibold">Расхождение нормативов</caption>
          <thead className="border-b border-slate-600 text-slate-300">
            <tr>
              <th scope="col" className="py-2 pr-1">Значение</th>
              <th scope="col" className="py-2 pr-1">Документ</th>
              <th scope="col" className="py-2 pr-1">Страница</th>
              <th scope="col" className="py-2">Условие</th>
            </tr>
          </thead>
          <tbody>
            {answer.norms_conflict.map(({ value, unit, designation, pdf_page, condition }, index) => (
              <tr key={index} className="border-b border-slate-700 align-top">
                <td className="py-2 pr-1">{value} {unit}</td>
                <td className="py-2 pr-1">{designation}</td>
                <td className="py-2 pr-1">{pdf_page}</td>
                <td className="py-2">{condition}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {sources.length > 0 && (
        <section className="grid min-w-0 gap-1.5">
          {answer.kind === 'diagnostic' && <h3 className="font-semibold">Источники</h3>}
          <SourceChips citations={sources} highlight={highlight} open={open} />
        </section>
      )}
      {limitations && (
        <section className="grid min-w-0 gap-1.5">
          <h3 className="font-semibold">Ограничения</h3>
          <ChatText text={limitations} />
        </section>
      )}
      {answer.parts_search_notice && (
        <p role="status" className="text-sm text-slate-300">{answer.parts_search_notice}</p>
      )}
    </>
  )
}
