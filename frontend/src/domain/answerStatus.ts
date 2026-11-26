export type AnswerStatus = 'answered' | 'partial' | 'conflict' | 'not_found' | 'refused'

interface AnswerStatusView {
  label: string
  tone: 'green' | 'yellow' | 'orange' | 'grey'
  hint: string
}

const statusViews = {
  answered: {
    label: 'Подтверждено руководством',
    tone: 'green',
    hint: 'Каждое число и шаг подтверждены цитатой из руководства этой машины.',
  },
  partial: {
    label: 'Подтверждено частично',
    tone: 'yellow',
    hint: 'Часть шагов или чисел не нашлась в цитатах — проверьте по ссылкам.',
  },
  conflict: {
    label: 'Руководства расходятся',
    tone: 'orange',
    hint: 'В руководствах разные значения — сравните таблицу ниже.',
  },
  not_found: {
    label: 'В руководстве нет ответа',
    tone: 'grey',
    hint: 'В руководствах этой машины ответа не нашлось.',
  },
  refused: {
    label: 'Вне руководств этой машины',
    tone: 'grey',
    hint: 'Вопрос относится к другому двигателю или узлу, которого нет у этой машины.',
  },
} satisfies Record<AnswerStatus, AnswerStatusView>

export function answerStatusView(
  status: string | null | undefined,
  { hasCitations, hasNearest }: { hasCitations: boolean; hasNearest: boolean },
): AnswerStatusView | undefined {
  if (status == null || !Object.hasOwn(statusViews, status)) return
  if (status === 'answered' && !hasCitations) return {
    label: 'По данным проверки',
    tone: 'grey',
    hint: 'Ответ основан на результате проверки, ссылок на руководство в нём нет.',
  }
  const view = statusViews[status as AnswerStatus]
  if (status === 'not_found' && hasNearest) return { ...view, hint: `${view.hint} Ниже — ближайшие разделы.` }
  return view
}
