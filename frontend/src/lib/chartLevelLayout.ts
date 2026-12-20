/**
 * Right-axis price tag anti-overlap layout solver.
 * Moves only the label boxes apart while keeping each tag's anchorY exact
 * so leader lines still point to the true price coordinate on the Y-axis.
 */
export interface PriceTagInput {
  anchorY: number
  height: number
}

export type PlacedPriceTag<T extends PriceTagInput> = T & {
  boxY: number
}

export function placePriceTags<T extends PriceTagInput>(
  tags: readonly T[],
  top: number,
  bottom: number,
  maxGap = 3,
): Array<PlacedPriceTag<T>> {
  if (tags.length === 0) return []
  const sorted = [...tags].sort((a, b) => a.anchorY - b.anchorY)
  const totalHeight = sorted.reduce((sum, tag) => sum + tag.height, 0)
  const available = Math.max(0, bottom - top - totalHeight)
  const gap = sorted.length > 1 ? Math.max(0, Math.min(maxGap, available / (sorted.length - 1))) : 0

  let nextTop = top
  const placed: Array<PlacedPriceTag<T>> = sorted.map(tag => {
    const boxY = Math.max(nextTop, tag.anchorY - tag.height / 2)
    nextTop = boxY + tag.height + gap
    return { ...tag, boxY }
  })

  let nextBottom = bottom
  for (let i = placed.length - 1; i >= 0; i--) {
    const tag = placed[i]
    tag.boxY = Math.min(tag.boxY, nextBottom - tag.height)
    nextBottom = tag.boxY - gap
  }

  // Final safety clamp to [top, bottom - height] if tags overflow container height
  for (let i = 0; i < placed.length; i++) {
    const tag = placed[i]
    tag.boxY = Math.max(top, Math.min(bottom - tag.height, tag.boxY))
  }

  return placed
}
