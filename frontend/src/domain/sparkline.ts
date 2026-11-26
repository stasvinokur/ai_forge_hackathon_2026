interface SparklinePoint {
  x: number
  y: number
}

export function sparklineGeometry(scores: readonly (number | null)[], threshold: number, width: number, height: number) {
  const padding = Math.min(4, width / 2, height / 2)
  const y = (value: number) => height - padding - value * (height - 2 * padding)
  const step = (width - 2 * padding) / Math.max(1, scores.length - 1)
  const segments: SparklinePoint[][] = []
  let segment: SparklinePoint[] = []

  scores.forEach((score, index) => {
    if (score === null) {
      if (segment.length > 0) segments.push(segment)
      segment = []
      return
    }
    const x = scores.length === 1 ? width / 2 : padding + index * step
    segment.push({ x, y: y(score) })
  })
  if (segment.length > 0) segments.push(segment)

  return { segments, thresholdY: y(threshold) }
}
