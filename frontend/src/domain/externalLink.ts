export function externalHttpLink(value: string | null): string | undefined {
  if (value === null) return
  try {
    const url = new URL(value)
    if ((url.protocol === 'https:' || url.protocol === 'http:') && !url.username && !url.password) {
      return url.href
    }
  } catch {
    // Пропускаем некорректную ссылку.
  }
}
