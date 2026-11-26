import type { AgentAnswer, Citation, CitationPage, PartsOffers } from './agent'

export interface ChatMessage {
  role: 'user' | 'agent'
  text: string
  answer?: AgentAnswer | null
  created_at: string
}

export interface ChatTurn {
  id: number
  question: string
  text: string
  answer?: AgentAnswer
  partsOffers?: PartsOffers[]
  error?: string
}

export interface CitationTarget {
  citation: CitationPage
  highlight?: string
}

const diagnosticSections = [
  { key: 'observations', title: 'Наблюдения', checklist: false },
  { key: 'hypotheses', title: 'Гипотезы', checklist: false },
  { key: 'checks', title: 'Проверки', checklist: true },
  { key: 'repair', title: 'Ремонт', checklist: true },
] as const

export function presentAnswer(answer: AgentAnswer, engine: string) {
  const { sections } = answer
  const refusal = answer.refusal_reason ? refusalMessage(answer.refusal_reason, engine, sections.answer) : undefined
  const details = !refusal && answer.kind === 'diagnostic'
    ? diagnosticSections.flatMap(({ key, title, checklist }) => {
        const section = sections[key]
        const content = typeof section === 'string' ? section.trim() : section
        return content && (typeof content === 'string' || content.steps.length) ? [{ title, checklist, content }] : []
      })
    : []
  const sources = uniqueCitationPages(answer.citations)
  const direct = refusal ? undefined : sections.answer?.trim()
  const hasCitedSteps = typeof sections.checks === 'object' || typeof sections.repair === 'object'
  const evidenceText = [sections.answer, sections.checks, sections.repair, sections.observations, sections.hypotheses]
    .filter((section): section is string => typeof section === 'string').join('\n')

  return {
    direct, refusal, details, sources,
    highlight: hasCitedSteps ? undefined : pageHighlight(evidenceText),
    limitations: refusal ? undefined : sections.limitations?.trim(),
  }
}

function refusalMessage(reason: string, engine: string, detail?: string): string {
  switch (reason) {
    case 'low_relevance':
      return `В руководстве на ${engine} не нашлось ответа. Рекомендую осмотр и дефектовку узла.`
    case 'unsupported_engine':
      return 'В базе нет руководства для указанного двигателя. Рекомендую осмотр и дефектовку узла.'
    case 'different_engine':
      return `У выбранной машины двигатель ${engine}. Выберите машину с двигателем, о котором спрашиваете.`
    case 'insufficient_data':
      return 'Данных недостаточно. Проведите осмотр и дефектовку узла.'
    case 'inapplicable':
      return detail?.trim() || 'Проверьте двигатель и комплектацию машины. Осмотрите узел по симптомам.'
    default:
      return detail?.trim() || 'Не удалось обосновать ответ по руководству. Рекомендую осмотр и дефектовку узла.'
  }
}

export function formatCitation({ designation, pdf_page }: CitationPage): string {
  return `${designation}, стр. ${pdf_page}`
}

export function citationPageKey({ doc_id, pdf_page }: CitationPage): string {
  return `${doc_id}:${pdf_page}`
}

function uniqueCitationPages(citations: Citation[]): Citation[] {
  return [...new Map(citations.map((citation) => [citationPageKey(citation), citation])).values()]
}

function pageHighlight(text: string): string | undefined {
  const line = text.split(/\r?\n/).find((line) => line.trim())?.trim()
  if (!line) return
  const quote = /«([^»\r\n]{4,90})»|"([^"\r\n]{4,90})"/u.exec(text)
  const fragment = (quote?.[1] ?? quote?.[2] ?? line.replace(/^(?:\d+[.)]|[-*•])\s+/u, ''))
    .replace(/\s+/gu, ' ').trim()
  if (fragment.length <= 90) return fragment || undefined
  return fragment.slice(0, 90).replace(/\s+\S*$/u, '')
}

interface ListItem {
  text: string
  number?: number
}

type TextBlock =
  | { kind: 'text'; text: string }
  | { kind: 'ordered' | 'unordered'; items: ListItem[] }

export function textBlocks(text: string, checklist = false): TextBlock[] {
  const blocks: TextBlock[] = []
  let previous: TextBlock | undefined
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) {
      previous = undefined
      continue
    }
    const numbered = /^(\d+)[.)]\s+(.+)$/u.exec(line)
    const bullet = /^[-*•]\s+(.+)$/u.exec(line)
    const kind = numbered || checklist ? 'ordered' : bullet ? 'unordered' : 'text'
    if (kind === 'text') {
      if (previous?.kind === 'text') previous.text += `\n${line}`
      else {
        previous = { kind, text: line }
        blocks.push(previous)
      }
    } else {
      if (previous?.kind !== kind) {
        previous = { kind, items: [] }
        blocks.push(previous)
      }
      previous.items.push({
        text: numbered?.[2] ?? bullet?.[1] ?? line,
        number: numbered ? Number(numbered[1]) : undefined,
      })
    }
  }
  return blocks
}
