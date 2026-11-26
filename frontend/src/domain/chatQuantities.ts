// Выделение величин для чтения. Подтверждение источниками выполняет сервер.
const decimal = String.raw`[+−-]?\d+(?:[.,]\d+)?`
const unit = String.raw`(?:[НN]\s*[·⋅∙*×.]?\s*[мm]|кгс\s*\/\s*см(?:²|\^?2)|об\.?\s*\/\s*мин|мин⁻¹|rpm|км\/ч|л\s*\/\s*мин|°\s*[СCF]|°|МПа|кПа|Па|бар|атм|мкм|мм|см|км|кг|кВт|Гц|%)`
const quantity = new RegExp(
  String.raw`((?<![\p{L}\d.,])${decimal}(?:[^\S\n]*(?:[–—−±-]|…|\.\.\.|до)[^\S\n]*${decimal})?[^\S\n]*${unit}(?![\p{L}\d]|[^\S\n]*\/))`,
  'iu',
)

export function splitChatQuantities(text: string): { text: string; quantity: boolean }[] {
  return text.split(quantity).map((part, index) => ({ text: part, quantity: index % 2 === 1 }))
}
