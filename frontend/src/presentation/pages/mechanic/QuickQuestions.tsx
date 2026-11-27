import { SectionLabel } from '../../components/SectionLabel'

const questions = ['Почему это опасно?', 'Можно ли своим ходом?', 'Момент затяжки', 'Как проверить?', 'На чём остановились?']

export function QuickQuestions({ disabled, ask }: { disabled: boolean; ask: (question: string) => void }) {
  return (
    <section className="grid min-w-0 gap-2" aria-labelledby="quick-questions">
      <SectionLabel as="h2" id="quick-questions">Быстрые вопросы</SectionLabel>
      <div className="flex flex-wrap gap-2">
        {questions.map((question) => (
          <button
            key={question} type="button" disabled={disabled} onClick={() => ask(question)}
            className="min-h-11 min-w-11 max-w-full cursor-pointer rounded-full border border-line bg-panel px-3 text-sm font-bold hover:border-muted disabled:cursor-default disabled:opacity-60"
          >
            {question}
          </button>
        ))}
      </div>
    </section>
  )
}
