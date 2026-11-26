const questions = ['Почему это опасно?', 'Можно ли своим ходом?', 'Момент затяжки', 'Как проверить?']

export function QuickQuestions({ disabled, ask }: { disabled: boolean; ask: (question: string) => void }) {
  return (
    <section className="grid min-w-0 gap-2" aria-labelledby="quick-questions">
      <h2 id="quick-questions" className="text-lg font-semibold">Быстрые вопросы</h2>
      <div className="grid grid-cols-2 gap-2">
        {questions.map((question) => (
          <button key={question} className="secondary-button min-w-0 px-2 text-sm" disabled={disabled} onClick={() => ask(question)}>
            {question}
          </button>
        ))}
      </div>
    </section>
  )
}
