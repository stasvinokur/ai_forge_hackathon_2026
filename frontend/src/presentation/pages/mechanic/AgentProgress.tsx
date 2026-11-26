import type { ChatTurn } from '../../../domain/chat'
import { IconCheck, IconClose } from '../../components/icons'
import { Panel } from '../../components/Panel'
import { SectionLabel } from '../../components/SectionLabel'

export function AgentProgress({ tools, toolState }: Pick<ChatTurn, 'tools' | 'toolState'>) {
  return (
    <Panel as="section" className="grid gap-2.5" aria-label="Ход работы агента">
      <SectionLabel as="p">Ход работы агента</SectionLabel>
      <ol role="list" className="grid gap-2" aria-live="polite">
        {tools?.map((label, index) => {
          const last = index === tools.length - 1
          const running = last && toolState === 'running'
          const interrupted = last && toolState === 'interrupted'
          return (
            <li key={index} className="flex min-w-0 items-center gap-2.5 text-sm">
              {running ? (
                <span aria-hidden="true" className="size-[22px] shrink-0 animate-spin rounded-full border-2 border-accent/30 border-t-accent" />
              ) : interrupted ? (
                <span className="grid size-[22px] shrink-0 place-items-center rounded-full bg-danger-bg text-danger-text"><IconClose size={14} /></span>
              ) : (
                <span className="grid size-[22px] shrink-0 place-items-center rounded-full bg-ok-bg text-ok"><IconCheck size={14} /></span>
              )}
              <span>{label}{running ? '…' : ''}</span>
              <span className="sr-only">{running ? 'Выполняется' : interrupted ? 'Прервано' : 'Выполнено'}</span>
            </li>
          )
        })}
      </ol>
    </Panel>
  )
}
