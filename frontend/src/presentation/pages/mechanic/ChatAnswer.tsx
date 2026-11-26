import type { ReactNode } from 'react'
import type { AgentAnswer } from '../../../domain/agent'
import { pageHighlight, presentAnswer, textBlocks } from '../../../domain/chat'
import type { CitationTarget } from '../../../domain/chat'
import { CitationChip, SourceChips } from './CitationChip'

export function ChatText({ text, checklist, stepSource }: {
  text: string
  checklist?: boolean
  stepSource?: (step: string) => ReactNode
}) {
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
                {stepSource && <div className="mt-1">{stepSource(text)}</div>}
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
  const stepCitation = sources.length === 1 ? sources[0] : undefined
  const stepSource = stepCitation
    ? (step: string) => <CitationChip target={{ citation: stepCitation, highlight: pageHighlight(step) }} open={open} />
    : undefined

  return (
    <>
      {refusal && <p role="status" className="rounded-lg border border-amber-700 bg-amber-950/55 px-3 py-2 text-amber-100">{refusal}</p>}
      {direct && <ChatText text={direct} />}
      {details.map(({ title, text, checklist }) => (
        <section key={title} className="grid min-w-0 gap-1.5">
          <h3 className="font-semibold">{title}</h3>
          <ChatText text={text} checklist={checklist} stepSource={checklist ? stepSource : undefined} />
        </section>
      ))}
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
    </>
  )
}
