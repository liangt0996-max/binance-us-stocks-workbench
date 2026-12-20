import type { OhlcvBar } from './trendEngine'

export type DrawingTool =
  | 'pointer'
  | 'trendline'
  | 'ray'
  | 'info'
  | 'extended'
  | 'trendAngle'
  | 'hline'
  | 'hray'
  | 'vline'
  | 'cross'
  | 'channel'
  | 'regress'
  | 'flat'
  | 'disjoint'
  | 'rect'
  | 'fib'
  | 'measure'

export type ActiveDrawingTool = Exclude<DrawingTool, 'pointer'>

export interface DrawingToolMeta {
  id: ActiveDrawingTool
  label: string
  points: 1 | 2 | 3
  group: 'line' | 'channel' | 'measure'
  shortcut?: string
  defaultColor?: string
}

export const DRAWING_TOOL_META: Record<ActiveDrawingTool, DrawingToolMeta> = {
  trendline: { id: 'trendline', label: '趋势线', points: 2, group: 'line', shortcut: 'Alt+T' },
  ray: { id: 'ray', label: '射线', points: 2, group: 'line' },
  info: { id: 'info', label: '信息线', points: 2, group: 'line' },
  extended: { id: 'extended', label: '延长线', points: 2, group: 'line' },
  trendAngle: { id: 'trendAngle', label: '趋势角度', points: 2, group: 'line' },
  hline: { id: 'hline', label: '水平线', points: 1, group: 'line', shortcut: 'Alt+H' },
  hray: { id: 'hray', label: '水平射线', points: 1, group: 'line', shortcut: 'Alt+J' },
  vline: { id: 'vline', label: '垂直线', points: 1, group: 'line', shortcut: 'Alt+V' },
  cross: { id: 'cross', label: '十字线', points: 1, group: 'line', shortcut: 'Alt+C' },
  channel: { id: 'channel', label: '平行通道', points: 3, group: 'channel' },
  regress: { id: 'regress', label: '回归趋势通道', points: 2, group: 'channel', defaultColor: '#A78BFA' },
  flat: { id: 'flat', label: '平顶 / 平底通道', points: 3, group: 'channel' },
  disjoint: { id: 'disjoint', label: '不相交通道', points: 3, group: 'channel' },
  rect: { id: 'rect', label: '矩形区间', points: 2, group: 'measure' },
  fib: { id: 'fib', label: '斐波那契回撤', points: 2, group: 'measure', defaultColor: '#F5A623' },
  measure: { id: 'measure', label: '区间测量', points: 2, group: 'measure' },
}

export const SHORTCUT_TO_TOOL: Record<string, ActiveDrawingTool> = {
  t: 'trendline',
  h: 'hline',
  j: 'hray',
  v: 'vline',
  c: 'cross',
}

/**
 * Timestamp-anchored drawing point (drift-proof when new bars arrive or
 * earlier history is prepended). Retains optional legacy `index` fallback.
 */
export interface DrawingPoint {
  time?: number
  barOffset?: number
  index?: number
  price: number
}

export interface ChartDrawing {
  id: string
  tool: ActiveDrawingTool
  points: DrawingPoint[]
  color: string
}

export interface Pixel {
  x: number
  y: number
}

export interface PlotBox {
  left: number
  right: number
  top: number
  bottom: number
}

export function createDrawingPoint(bars: readonly OhlcvBar[], index: number, price: number): DrawingPoint {
  if (bars.length === 0) return { index, price }
  if (index >= 0 && index < bars.length) {
    return { time: bars[index].time, index, price }
  }
  if (index >= bars.length) {
    const last = bars[bars.length - 1]
    return { time: last.time, barOffset: index - (bars.length - 1), index, price }
  }
  const first = bars[0]
  return { time: first.time, barOffset: index, index, price }
}

/**
 * Resolves a DrawingPoint back to a bar index in the current `bars` array.
 * Uses binary search on `point.time` so drawings stay locked to their exact
 * candle regardless of prepended history or live bar appends.
 */
export function resolvePointIndex(point: DrawingPoint, bars: readonly OhlcvBar[]): number {
  if (bars.length === 0) return point.index ?? 0
  if (typeof point.time === 'number' && Number.isFinite(point.time)) {
    const target = point.time
    const offset = point.barOffset ?? 0
    if (target <= bars[0].time) {
      if (bars.length >= 2) {
        const dt = Math.max(1, bars[1].time - bars[0].time)
        const stepsBefore = Math.round((target - bars[0].time) / dt)
        return stepsBefore + offset
      }
      return offset
    }
    const lastIdx = bars.length - 1
    if (target >= bars[lastIdx].time) {
      if (bars.length >= 2) {
        const dt = Math.max(1, bars[lastIdx].time - bars[lastIdx - 1].time)
        const stepsAfter = Math.round((target - bars[lastIdx].time) / dt)
        return lastIdx + stepsAfter + offset
      }
      return lastIdx + offset
    }
    let lo = 0
    let hi = lastIdx
    while (lo <= hi) {
      const mid = (lo + hi) >>> 1
      const t = bars[mid].time
      if (t === target) return mid + offset
      if (t < target) lo = mid + 1
      else hi = mid - 1
    }
    // Nearest bar between hi and lo
    const leftDist = Math.abs(target - bars[hi].time)
    const rightDist = Math.abs(bars[lo].time - target)
    return (leftDist <= rightDist ? hi : lo) + offset
  }
  return point.index ?? 0
}

export type LineKind = 'segment' | 'ray' | 'extended'

/**
 * Liang-Barsky line clipper for segment, ray (a -> +inf), or full extended line.
 */
export function clipLine(
  a: Pixel,
  b: Pixel,
  plot: PlotBox,
  kind: LineKind = 'segment',
): [Pixel, Pixel] | null {
  const dx = b.x - a.x
  const dy = b.y - a.y
  if (Math.abs(dx) < 1e-6 && Math.abs(dy) < 1e-6) return null

  let tMin = kind === 'extended' ? -Infinity : 0
  let tMax = kind === 'segment' ? 1 : Infinity

  const axes: Array<[number, number, number, number]> = [
    [a.x, dx, plot.left, plot.right],
    [a.y, dy, plot.top, plot.bottom],
  ]

  for (const [origin, delta, low, high] of axes) {
    if (Math.abs(delta) < 1e-9) {
      if (origin < low || origin > high) return null
      continue
    }
    let t0 = (low - origin) / delta
    let t1 = (high - origin) / delta
    if (t0 > t1) [t0, t1] = [t1, t0]
    tMin = Math.max(tMin, t0)
    tMax = Math.min(tMax, t1)
    if (tMin > tMax) return null
  }

  if (!Number.isFinite(tMin) || !Number.isFinite(tMax)) return null
  return [
    { x: a.x + dx * tMin, y: a.y + dy * tMin },
    { x: a.x + dx * tMax, y: a.y + dy * tMax },
  ]
}

/**
 * Computes the second boundary of a 3-point channel:
 * - channel: parallel to a->b passing through c
 * - flat: horizontal line at c.y spanning [a.x, b.x]
 * - disjoint: second line anchored at c with opposite slope or free tilt through (a.x, c.y) -> (b.x, b.y + (c.y - a.y))
 */
export function channelBoundary(
  tool: 'channel' | 'flat' | 'disjoint',
  a: Pixel,
  b: Pixel,
  c: Pixel,
): [Pixel, Pixel] {
  if (tool === 'flat') {
    return [
      { x: a.x, y: c.y },
      { x: b.x, y: c.y },
    ]
  }
  if (tool === 'disjoint') {
    // Anchor starting end at (a.x, c.y) and mirror slope relative to c
    const dx = b.x - a.x
    const dy = b.y - a.y
    const t = Math.abs(dx) > 1 ? (c.x - a.x) / dx : 0
    const yAtC = a.y + dy * t
    const spread = c.y - yAtC
    // Diverging/converging channel: second edge starts at (a.x, c.y) and ends at (b.x, b.y + spread * 0.35)
    return [
      { x: a.x, y: c.y },
      { x: b.x, y: b.y + spread },
    ]
  }
  // Parallel channel
  const dx = b.x - a.x
  const dy = b.y - a.y
  const t = Math.abs(dx) > 1 ? (c.x - a.x) / dx : 0
  const lineYAtC = a.y + dy * t
  const offY = c.y - lineYAtC
  return [
    { x: a.x, y: a.y + offY },
    { x: b.x, y: b.y + offY },
  ]
}

export interface RegressionBandResult {
  firstIndex: number
  lastIndex: number
  startPrice: number
  endPrice: number
  stdDev: number
  rSquared: number
}

/**
 * Ordinary least-squares linear regression channel over [fromIdx, toIdx] closes.
 */
export function regressionBand(
  bars: readonly OhlcvBar[],
  fromIdx: number,
  toIdx: number,
): RegressionBandResult | null {
  if (bars.length < 2) return null
  const firstIndex = Math.max(0, Math.min(bars.length - 1, Math.min(fromIdx, toIdx)))
  const lastIndex = Math.max(0, Math.min(bars.length - 1, Math.max(fromIdx, toIdx)))
  const count = lastIndex - firstIndex + 1
  if (count < 2) return null

  const mid = (count - 1) / 2
  const base = bars[firstIndex].close
  let sumY = 0
  let cov = 0
  for (let i = 0; i < count; i++) {
    const y = bars[firstIndex + i].close - base
    sumY += y
    cov += (i - mid) * y
  }
  const varX = (count * (count * count - 1)) / 12
  if (varX <= 0) return null
  const slope = cov / varX
  const meanY = sumY / count
  const startOffset = meanY - slope * mid

  let ssRes = 0
  let ssTot = 0
  for (let i = 0; i < count; i++) {
    const actual = bars[firstIndex + i].close - base
    const pred = startOffset + slope * i
    const err = actual - pred
    ssRes += err * err
    const dev = actual - meanY
    ssTot += dev * dev
  }

  const stdDev = Math.sqrt(ssRes / count)
  const rSquared = ssTot > 1e-12 ? Math.max(0, Math.min(1, 1 - ssRes / ssTot)) : 0

  return {
    firstIndex,
    lastIndex,
    startPrice: base + startOffset,
    endPrice: base + startOffset + slope * (count - 1),
    stdDev,
    rSquared,
  }
}
