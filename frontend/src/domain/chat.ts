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
  tools?: string[]
  toolState?: 'running' | 'finished' | 'interrupted'
}

export interface CitationTarget {
  citation: CitationPage
  highlight?: string
  excerpt?: string
}

const diagnosticSections = [
  { key: 'observations', title: 'Наблюдения', checklist: false },
  { key: 'hypotheses', title: 'Гипотезы', checklist: false },
  { key: 'checks', title: 'Проверки', checklist: true },
  { key: 'repair', title: 'Ремонт', checklist: true },
] as const

export function presentAnswer(answer: AgentAnswer, engine: string) {
  const { sections } = answer
  const hasNormsConflict = !!answer.norms_conflict?.length
  const answerText = sectionText(sections.answer, hasNormsConflict)
  const limitations = sectionText(sections.limitations, hasNormsConflict)
  const diagnosticRefusal = answer.kind === 'diagnostic' && answer.refusal_reason && limitations
  const refusal = answer.refusal_reason && !diagnosticRefusal
    ? answerText || fallbackRefusalMessage(answer.refusal_reason, engine)
    : undefined
  const details = !refusal && answer.kind === 'diagnostic'
    ? diagnosticSections.flatMap(({ key, title, checklist }) => {
        if (diagnosticRefusal && key !== 'observations') return []
        const section = sections[key]
        const content = typeof section === 'string' ? sectionText(section, hasNormsConflict) : section
        return content && (typeof content === 'string' || content.steps.length) ? [{ title, checklist, content }] : []
      })
    : []
  const direct = answer.refusal_reason ? undefined : answerText
  const hasCitedSteps = typeof sections.checks === 'object' || typeof sections.repair === 'object'
  const evidenceText = [sections.answer, sections.checks, sections.repair, sections.observations, sections.hypotheses]
    .filter((section): section is string => typeof section === 'string').join('\n')
  const highlight = hasCitedSteps ? undefined : pageHighlight(evidenceText)
  const contact = answer.manufacturer_contact
  const sources = uniqueCitationPages(answer.citations.filter((citation) =>
    citation.chunk_id !== contact?.citation.chunk_id || citation.pdf_page !== contact.citation.pdf_page,
  )).map((citation) => citationTarget(citation, highlight))

  return {
    direct, refusal, details, sources,
    limitations: refusal ? undefined : limitations,
  }
}

function sectionText(section: string | undefined, hasNormsConflict: boolean): string | undefined {
  if (!hasNormsConflict) return section?.trim()
  return section?.split(/\r?\n/).filter((line) => {
    const trimmed = line.trim()
    return !trimmed.startsWith('|') || !trimmed.endsWith('|')
  }).join('\n').trim()
}

function fallbackRefusalMessage(reason: string, engine: string): string {
  switch (reason) {
    case 'low_relevance':
      return `В руководстве на ${engine} нет ответа. Сфотографируйте маркировку узла и зафиксируйте наблюдаемый симптом.`
    case 'unsupported_engine':
      return 'В базе нет руководства для указанного двигателя. Рекомендую осмотр и дефектовку узла.'
    case 'different_engine':
      return `У выбранной машины двигатель ${engine}. Выберите машину с двигателем, о котором спрашиваете.`
    case 'insufficient_data':
      return 'В руководстве нет ответа. Сфотографируйте маркировку узла и зафиксируйте наблюдаемый симптом.'
    case 'inapplicable':
      return 'Проверьте двигатель и комплектацию машины. Осмотрите узел по симптомам.'
    default:
      return 'Не удалось обосновать ответ по руководству. Рекомендую осмотр и дефектовку узла.'
  }
}

export function formatCitation({ designation, pdf_page }: CitationPage): string {
  return `${designation}, стр. ${pdf_page}`
}

export function citationTarget(
  { doc_id, designation, pdf_page, excerpt }: CitationPage & { excerpt?: string },
  fallbackHighlight?: string,
): CitationTarget {
  const sourceExcerpt = excerpt?.trim() ? excerpt : undefined
  return { citation: { doc_id, designation, pdf_page }, highlight: sourceExcerpt ?? fallbackHighlight, excerpt: sourceExcerpt }
}

export function citationPageKey({ doc_id, pdf_page }: CitationPage): string {
  return `${doc_id}:${pdf_page}`
}

function uniqueCitationPages(citations: Citation[]): Citation[] {
  const pages = new Map<string, Citation>()
  for (const citation of citations) {
    const key = citationPageKey(citation)
    if (citation.excerpt?.trim() || !pages.get(key)?.excerpt?.trim()) pages.set(key, citation)
  }
  return [...pages.values()]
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
