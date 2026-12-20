/**
 * Pure TypeScript Technical Analysis, Dual-Layer Chan-Theory Structure,
 * Breakout Anchored VWAP, Same-Slot RVOL, Wilder Regime & Multi-Timeframe Engine.
 * Runs 100% client-side with zero external runtime dependencies and zero lookahead bias.
 */

export interface OhlcvBar {
  time: number // Unix seconds
  open: number
  high: number
  low: number
  close: number
  volume: number
  closed?: boolean
}

export interface StrokePoint {
  index: number
  time: number
  price: number
  type: 'high' | 'low'
  label?: string
  /** Anti-lookahead: exact bar index & timestamp when the fractal was confirmed on the right */
  confirmedIndex?: number
  confirmedTime?: number
}

export interface CentralHub {
  id: string
  layer: 'stroke' | 'segment'
  startIndex: number
  endIndex: number
  zg: number // 中枢上沿 (min of overlapping highs)
  zd: number // 中枢下沿 (max of overlapping lows)
  gg: number // 中枢最高点
  dd: number // 中枢最低点
}

export interface CenterBreakoutInfo {
  hubId: string
  layer: 'stroke' | 'segment'
  direction: 'up' | 'down'
  breakoutIndex: number
  breakoutTime: number
  boundaryPrice: number
  vwapSeries: Array<number | null>
}

export interface TradePlan {
  side: 'long' | 'short'
  bias: '偏多' | '偏空' | '震荡'
  entryLow: number
  entryHigh: number
  confirmPrice: number
  stopLoss: number
  tp1: number
  tp2: number
  rrRatio: number
  /** Distance (%) to nearest entry boundary when outside zone; 0 when inside zone */
  distancePct: number
  waitingCloseConfirm: boolean
  triggerTag: '突破' | '跌破' | '回踩' | '反弹'
  statusLabel: string
}

export interface MarketRegimeInfo {
  state: 'trend' | 'range' | 'transition' | 'volatile'
  stateLabel: '趋势' | '震荡' | '过渡' | '高波'
  direction: 'long' | 'short' | 'neutral'
  adx: number | null
  atrPct: number | null
  volatilityPercentile: number | null
}

export interface RelativeVolumeInfo {
  ratio: number | null
  mode: 'same-slot' | 'rolling'
  sampleCount: number
  label: string
}

export interface TrendStructure {
  strokes: StrokePoint[]
  /** Primary stroke-level hubs (backward-compatible alias) */
  hubs: CentralHub[]
  strokeHubs: CentralHub[]
  segmentHubs: CentralHub[]
  breakout: CenterBreakoutInfo | null
  bias: '偏多' | '偏空' | '震荡'
  longPlan: TradePlan | null
  shortPlan: TradePlan | null
  regime: MarketRegimeInfo
  rvol: RelativeVolumeInfo
}

export function calcSMA(values: number[], period: number): Array<number | null> {
  const out: Array<number | null> = new Array(values.length).fill(null)
  if (period <= 0) return out
  let sum = 0
  for (let i = 0; i < values.length; i++) {
    sum += values[i]
    if (i >= period) sum -= values[i - period]
    if (i >= period - 1) out[i] = sum / period
  }
  return out
}

export function calcEMA(values: number[], period: number): Array<number | null> {
  const out: Array<number | null> = new Array(values.length).fill(null)
  if (period <= 0 || values.length === 0) return out
  const k = 2 / (period + 1)
  let prev: number | null = null
  for (let i = 0; i < values.length; i++) {
    const v = values[i]
    if (prev === null) {
      prev = v
    } else {
      prev = v * k + prev * (1 - k)
    }
    if (i >= period - 1) out[i] = prev
  }
  return out
}

export function calcBOLL(values: number[], period = 20, mult = 2) {
  const mid = calcSMA(values, period)
  const upper: Array<number | null> = new Array(values.length).fill(null)
  const lower: Array<number | null> = new Array(values.length).fill(null)
  for (let i = period - 1; i < values.length; i++) {
    const m = mid[i]!
    let sq = 0
    for (let j = i - period + 1; j <= i; j++) {
      const d = values[j] - m
      sq += d * d
    }
    const sd = Math.sqrt(sq / period)
    upper[i] = m + mult * sd
    lower[i] = m - mult * sd
  }
  return { mid, upper, lower }
}

export function calcVWAP(bars: OhlcvBar[]): Array<number | null> {
  const out: Array<number | null> = new Array(bars.length).fill(null)
  let cumPV = 0
  let cumV = 0
  for (let i = 0; i < bars.length; i++) {
    const tp = (bars[i].high + bars[i].low + bars[i].close) / 3
    const v = Math.max(bars[i].volume, 0)
    cumPV += tp * v
    cumV += v
    out[i] = cumV > 0 ? cumPV / cumV : tp
  }
  return out
}

export function calcATR(bars: OhlcvBar[], period = 14): Array<number | null> {
  const out: Array<number | null> = new Array(bars.length).fill(null)
  if (bars.length === 0) return out
  const tr: number[] = []
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i]
    if (i === 0) {
      tr.push(b.high - b.low)
    } else {
      const pc = bars[i - 1].close
      tr.push(Math.max(b.high - b.low, Math.abs(b.high - pc), Math.abs(b.low - pc)))
    }
  }
  let atr: number | null = null
  for (let i = 0; i < tr.length; i++) {
    if (i < period - 1) continue
    if (atr === null) {
      let sum = 0
      for (let j = i - period + 1; j <= i; j++) sum += tr[j]
      atr = sum / period
    } else {
      atr = (atr * (period - 1) + tr[i]) / period
    }
    out[i] = atr
  }
  return out
}

export function calcSuperTrend(bars: OhlcvBar[], period = 10, mult = 3) {
  const atr = calcATR(bars, period)
  const line: Array<number | null> = new Array(bars.length).fill(null)
  const dir: Array<1 | -1> = new Array(bars.length).fill(1)
  let upperBand = 0
  let lowerBand = 0
  let trend: 1 | -1 = 1
  for (let i = 0; i < bars.length; i++) {
    const a = atr[i]
    if (a == null) continue
    const hl2 = (bars[i].high + bars[i].low) / 2
    const basicUpper = hl2 + mult * a
    const basicLower = hl2 - mult * a
    if (i === period - 1) {
      upperBand = basicUpper
      lowerBand = basicLower
    } else {
      const prevClose = bars[i - 1].close
      upperBand = basicUpper < upperBand || prevClose > upperBand ? basicUpper : upperBand
      lowerBand = basicLower > lowerBand || prevClose < lowerBand ? basicLower : lowerBand
    }
    if (trend === 1 && bars[i].close < lowerBand) trend = -1
    else if (trend === -1 && bars[i].close > upperBand) trend = 1
    dir[i] = trend
    line[i] = trend === 1 ? lowerBand : upperBand
  }
  return { line, dir }
}

export function calcMACD(values: number[], fast = 12, slow = 26, signal = 9) {
  const emaF = calcEMA(values, fast)
  const emaS = calcEMA(values, slow)
  const dif: Array<number | null> = values.map((_, i) =>
    emaF[i] != null && emaS[i] != null ? emaF[i]! - emaS[i]! : null,
  )
  const dea: Array<number | null> = new Array(values.length).fill(null)
  const hist: Array<number | null> = new Array(values.length).fill(null)
  const k = 2 / (signal + 1)
  let prevDea: number | null = null
  for (let i = 0; i < dif.length; i++) {
    const d = dif[i]
    if (d == null) continue
    if (prevDea == null) prevDea = d
    else prevDea = d * k + prevDea * (1 - k)
    dea[i] = prevDea
    hist[i] = (d - prevDea) * 2
  }
  return { dif, dea, hist }
}

export function calcRSI(values: number[], period = 14): Array<number | null> {
  const out: Array<number | null> = new Array(values.length).fill(null)
  if (values.length <= period) return out
  let avgGain = 0
  let avgLoss = 0
  for (let i = 1; i <= period; i++) {
    const diff = values[i] - values[i - 1]
    if (diff >= 0) avgGain += diff
    else avgLoss -= diff
  }
  avgGain /= period
  avgLoss /= period
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss)
  for (let i = period + 1; i < values.length; i++) {
    const diff = values[i] - values[i - 1]
    const g = diff > 0 ? diff : 0
    const l = diff < 0 ? -diff : 0
    avgGain = (avgGain * (period - 1) + g) / period
    avgLoss = (avgLoss * (period - 1) + l) / period
    out[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss)
  }
  return out
}

export function calcKDJ(bars: OhlcvBar[], period = 9) {
  const kArr: Array<number | null> = new Array(bars.length).fill(null)
  const dArr: Array<number | null> = new Array(bars.length).fill(null)
  const jArr: Array<number | null> = new Array(bars.length).fill(null)
  let kVal = 50
  let dVal = 50
  for (let i = 0; i < bars.length; i++) {
    const start = Math.max(0, i - period + 1)
    let hi = -Infinity
    let lo = Infinity
    for (let j = start; j <= i; j++) {
      if (bars[j].high > hi) hi = bars[j].high
      if (bars[j].low < lo) lo = bars[j].low
    }
    const rsv = hi === lo ? 50 : ((bars[i].close - lo) / (hi - lo)) * 100
    kVal = (2 / 3) * kVal + (1 / 3) * rsv
    dVal = (2 / 3) * dVal + (1 / 3) * kVal
    const jVal = 3 * kVal - 2 * dVal
    if (i >= period - 1) {
      kArr[i] = kVal
      dArr[i] = dVal
      jArr[i] = jVal
    }
  }
  return { k: kArr, d: dArr, j: jArr }
}

/**
 * Wilder ADX14 + Prior-Only 252-Bar ATR% Percentile Market Regime Classifier.
 * Strictly avoids lookahead bias by computing volatility percentile against prior bars only.
 */
export function calcMarketRegime(bars: readonly OhlcvBar[]): MarketRegimeInfo {
  const valid = bars.filter(
    b =>
      b.closed !== false &&
      Number.isFinite(b.high) &&
      Number.isFinite(b.low) &&
      Number.isFinite(b.close) &&
      b.close > 0 &&
      b.high >= b.low,
  )
  const period = 14
  if (valid.length < period * 2 + 2) {
    return {
      state: 'transition',
      stateLabel: '过渡',
      direction: 'neutral',
      adx: null,
      atrPct: null,
      volatilityPercentile: null,
    }
  }

  let trSum = 0
  let plusSum = 0
  let minusSum = 0
  const dxList: number[] = []
  const atrPctList: number[] = []

  let smoothTR = 0
  let smoothPlus = 0
  let smoothMinus = 0
  let adx: number | null = null
  let lastPlusDI = 0
  let lastMinusDI = 0

  for (let i = 1; i < valid.length; i++) {
    const cur = valid[i]
    const prev = valid[i - 1]
    const tr = Math.max(cur.high - cur.low, Math.abs(cur.high - prev.close), Math.abs(cur.low - prev.close))
    const upMove = cur.high - prev.high
    const downMove = prev.low - cur.low
    const plusDM = upMove > downMove && upMove > 0 ? upMove : 0
    const minusDM = downMove > upMove && downMove > 0 ? downMove : 0

    if (i <= period) {
      trSum += tr
      plusSum += plusDM
      minusSum += minusDM
      if (i === period) {
        smoothTR = trSum
        smoothPlus = plusSum
        smoothMinus = minusSum
      } else {
        continue
      }
    } else {
      smoothTR = smoothTR - smoothTR / period + tr
      smoothPlus = smoothPlus - smoothPlus / period + plusDM
      smoothMinus = smoothMinus - smoothMinus / period + minusDM
    }

    const atrVal = smoothTR / period
    atrPctList.push((atrVal / cur.close) * 100)
    const pdi = smoothTR > 0 ? (smoothPlus / smoothTR) * 100 : 0
    const mdi = smoothTR > 0 ? (smoothMinus / smoothTR) * 100 : 0
    lastPlusDI = pdi
    lastMinusDI = mdi
    const denom = pdi + mdi
    const dx = denom > 0 ? (Math.abs(pdi - mdi) / denom) * 100 : 0
    dxList.push(dx)

    if (dxList.length === period) {
      adx = dxList.reduce((a, b) => a + b, 0) / period
    } else if (dxList.length > period && adx !== null) {
      adx = (adx * (period - 1) + dx) / period
    }
  }

  const latestAtrPct = atrPctList.length > 0 ? atrPctList[atrPctList.length - 1] : null
  const priorAtr = atrPctList.slice(Math.max(0, atrPctList.length - 1 - 252), atrPctList.length - 1)
  let volPctile: number | null = null
  if (latestAtrPct !== null && priorAtr.length >= 30) {
    let below = 0
    let equal = 0
    for (const v of priorAtr) {
      if (v < latestAtrPct) below++
      else if (v === latestAtrPct) equal++
    }
    volPctile = Number((((below + 0.5 * equal) / priorAtr.length) * 100).toFixed(1))
  }

  const isVolatile =
    (latestAtrPct !== null && latestAtrPct >= 5.0) ||
    (latestAtrPct !== null && latestAtrPct >= 2.0 && volPctile !== null && volPctile >= 95)

  let state: MarketRegimeInfo['state'] = 'transition'
  let stateLabel: MarketRegimeInfo['stateLabel'] = '过渡'
  let direction: MarketRegimeInfo['direction'] = 'neutral'

  if (isVolatile) {
    state = 'volatile'
    stateLabel = '高波'
  } else if (adx !== null && adx >= 25) {
    state = 'trend'
    stateLabel = '趋势'
    direction = lastPlusDI > lastMinusDI ? 'long' : lastMinusDI > lastPlusDI ? 'short' : 'neutral'
  } else if (adx !== null && adx < 20) {
    state = 'range'
    stateLabel = '震荡'
  }

  return {
    state,
    stateLabel,
    direction,
    adx: adx !== null ? Number(adx.toFixed(1)) : null,
    atrPct: latestAtrPct !== null ? Number(latestAtrPct.toFixed(2)) : null,
    volatilityPercentile: volPctile,
  }
}

/**
 * Same-Slot Relative Volume (RVOL) for US stocks intraday bars (compares current
 * bar strictly against the same UTC/exchange minute-of-day across prior days,
 * guarding against zero-encoded missing volume). Falls back to 20-bar rolling
 * non-zero average for 24x7 crypto or daily+ timeframes.
 */
export function calcSameSlotRVOL(
  bars: readonly OhlcvBar[],
  market: string,
  interval: string,
): RelativeVolumeInfo {
  const closed = bars.filter(b => b.closed !== false)
  const last = closed[closed.length - 1] ?? bars[bars.length - 1]
  if (!last || !Number.isFinite(last.volume) || last.volume <= 0) {
    return { ratio: null, mode: 'rolling', sampleCount: 0, label: '量能 --' }
  }

  const isIntraday = !['1d', '1w', '1M'].includes(interval)
  const useSameSlot = market === 'us' && isIntraday

  if (useSameSlot) {
    const slotMod = last.time % 86400
    const sameSlotHistory = closed
      .slice(0, -1)
      .filter(b => b.volume > 0 && Math.abs((b.time % 86400) - slotMod) <= 60)
      .slice(-20)
    if (sameSlotHistory.length >= 3) {
      const avg = sameSlotHistory.reduce((s, b) => s + b.volume, 0) / sameSlotHistory.length
      const ratio = avg > 0 ? Number((last.volume / avg).toFixed(2)) : null
      return {
        ratio,
        mode: 'same-slot',
        sampleCount: sameSlotHistory.length,
        label: ratio !== null ? `同槽量比 ${ratio.toFixed(2)}x` : '量能 --',
      }
    }
  }

  const recent = closed.slice(-21, -1).filter(b => b.volume > 0)
  if (recent.length < 3) {
    return { ratio: null, mode: 'rolling', sampleCount: recent.length, label: '量能 --' }
  }
  const avg = recent.reduce((s, b) => s + b.volume, 0) / recent.length
  const ratio = avg > 0 ? Number((last.volume / avg).toFixed(2)) : null
  return {
    ratio,
    mode: 'rolling',
    sampleCount: recent.length,
    label: ratio !== null ? `相对量比 ${ratio.toFixed(2)}x` : '量能 --',
  }
}

function buildHubsFromStrokes(strokes: readonly StrokePoint[], layer: 'stroke' | 'segment'): CentralHub[] {
  const hubs: CentralHub[] = []
  let idx = 0
  while (idx + 3 < strokes.length) {
    const s1a = strokes[idx]
    const s1b = strokes[idx + 1]
    const s2b = strokes[idx + 2]
    const s3b = strokes[idx + 3]

    const hi1 = Math.max(s1a.price, s1b.price)
    const lo1 = Math.min(s1a.price, s1b.price)
    const hi2 = Math.max(s1b.price, s2b.price)
    const lo2 = Math.min(s1b.price, s2b.price)
    const hi3 = Math.max(s2b.price, s3b.price)
    const lo3 = Math.min(s2b.price, s3b.price)

    const zg = Math.min(hi1, hi2, hi3)
    const zd = Math.max(lo1, lo2, lo3)

    if (zg > zd) {
      let endIdx = idx + 3
      let gg = Math.max(hi1, hi2, hi3)
      let dd = Math.min(lo1, lo2, lo3)
      while (endIdx + 1 < strokes.length) {
        const na = strokes[endIdx]
        const nb = strokes[endIdx + 1]
        const nhi = Math.max(na.price, nb.price)
        const nlo = Math.min(na.price, nb.price)
        if (Math.min(nhi, zg) > Math.max(nlo, zd)) {
          endIdx += 1
          gg = Math.max(gg, nhi)
          dd = Math.min(dd, nlo)
        } else {
          break
        }
      }
      // Stable ID anchored at formation endpoints (does not change when extended)
      const stableId = `${layer}:${s1a.time}:${s3b.time}`
      hubs.push({
        id: stableId,
        layer,
        startIndex: strokes[idx].index,
        endIndex: strokes[endIdx].index,
        zg,
        zd,
        gg,
        dd,
      })
      idx = endIdx
    } else {
      idx += 1
    }
  }
  return hubs
}

/**
 * Computes Anchored VWAP starting from the exact bar where price broke out of
 * the latest prior central hub (zero lookahead: hub is formed strictly before breakout bar).
 */
export function calcBreakoutVWAP(
  bars: readonly OhlcvBar[],
  hubs: readonly CentralHub[],
): CenterBreakoutInfo | null {
  if (bars.length < 20 || hubs.length === 0) return null
  const lastHub = hubs[hubs.length - 1]
  // Search for first confirmed close crossing above zg or below zd after hub formation
  let breakoutIdx = -1
  let direction: 'up' | 'down' = 'up'
  let boundaryPrice = lastHub.zg

  const searchStart = Math.max(1, lastHub.endIndex)
  for (let i = searchStart; i < bars.length; i++) {
    const prev = bars[i - 1].close
    const cur = bars[i].close
    if (prev <= lastHub.zg && cur > lastHub.zg) {
      breakoutIdx = i
      direction = 'up'
      boundaryPrice = lastHub.zg
    } else if (prev >= lastHub.zd && cur < lastHub.zd) {
      breakoutIdx = i
      direction = 'down'
      boundaryPrice = lastHub.zd
    }
  }

  if (breakoutIdx < 0) return null

  const vwapSeries: Array<number | null> = new Array(bars.length).fill(null)
  let cumPV = 0
  let cumV = 0
  for (let i = breakoutIdx; i < bars.length; i++) {
    const tp = (bars[i].high + bars[i].low + bars[i].close) / 3
    const v = Math.max(bars[i].volume, 0)
    cumPV += tp * v
    cumV += v
    vwapSeries[i] = cumV > 0 ? cumPV / cumV : tp
  }

  return {
    hubId: lastHub.id,
    layer: lastHub.layer,
    direction,
    breakoutIndex: breakoutIdx,
    breakoutTime: bars[breakoutIdx].time,
    boundaryPrice,
    vwapSeries,
  }
}

/**
 * Lookahead-safe higher-timeframe bar aggregator/slicer.
 * Guarantees that at `cutoffSec`, ONLY fully completed higher-timeframe bars
 * whose closing time <= cutoffSec are returned.
 */
export function filterLookaheadSafeBars(
  bars: readonly OhlcvBar[],
  interval: string,
  cutoffSec: number | null,
): OhlcvBar[] {
  if (cutoffSec === null || !Number.isFinite(cutoffSec)) return [...bars]
  const spanMap: Record<string, number> = {
    '1m': 60,
    '5m': 300,
    '15m': 900,
    '30m': 1800,
    '1h': 3600,
    '4h': 14400,
    '1d': 86400,
    '1w': 604800,
  }
  const span = spanMap[interval] ?? 3600
  return bars.filter(b => b.time + span <= cutoffSec)
}

/**
 * Chan-Theory Dual-Layer Structural Trend Detector
 * (Fractals with Confirmation Time -> Strokes -> Stroke Hubs & Segment Hubs -> Anchored Breakout VWAP -> Trade Plans)
 */
export function computeTrendStructure(
  bars: OhlcvBar[],
  lookback = 3,
  market = 'us',
  interval = '1d',
): TrendStructure {
  const regime = calcMarketRegime(bars)
  const rvol = calcSameSlotRVOL(bars, market, interval)

  if (bars.length < 15) {
    return {
      strokes: [],
      hubs: [],
      strokeHubs: [],
      segmentHubs: [],
      breakout: null,
      bias: '震荡',
      longPlan: null,
      shortPlan: null,
      regime,
      rvol,
    }
  }

  // 1. Swing Fractals (顶底分型) with explicit right-side confirmation index/time (anti-repaint audit)
  const rawPivots: StrokePoint[] = []
  for (let i = lookback; i < bars.length - lookback; i++) {
    let isHigh = true
    let isLow = true
    for (let j = i - lookback; j <= i + lookback; j++) {
      if (j === i) continue
      if (bars[j].high >= bars[i].high) isHigh = false
      if (bars[j].low <= bars[i].low) isLow = false
    }
    const confIdx = i + lookback
    if (isHigh) {
      rawPivots.push({
        index: i,
        time: bars[i].time,
        price: bars[i].high,
        type: 'high',
        confirmedIndex: confIdx,
        confirmedTime: bars[confIdx].time,
      })
    } else if (isLow) {
      rawPivots.push({
        index: i,
        time: bars[i].time,
        price: bars[i].low,
        type: 'low',
        confirmedIndex: confIdx,
        confirmedTime: bars[confIdx].time,
      })
    }
  }

  // 2. Strictly alternating High-Low strokes (笔)
  const strokes: StrokePoint[] = []
  for (const p of rawPivots) {
    if (strokes.length === 0) {
      strokes.push({ ...p })
      continue
    }
    const last = strokes[strokes.length - 1]
    if (last.type === p.type) {
      if ((p.type === 'high' && p.price > last.price) || (p.type === 'low' && p.price < last.price)) {
        strokes[strokes.length - 1] = { ...p }
      }
    } else if (p.index - last.index >= 4) {
      strokes.push({ ...p })
    }
  }

  // 3. Dual-layer Hubs: Stroke Hubs (笔中枢) + Segment Hubs (线段中枢 from major swing strokes)
  const strokeHubs = buildHubsFromStrokes(strokes, 'stroke')

  // Build higher-order segment pivots (every alternating swing breaking prior extreme)
  const segmentPivots: StrokePoint[] = []
  for (let i = 0; i < strokes.length; i++) {
    const s = strokes[i]
    if (segmentPivots.length < 2) {
      segmentPivots.push(s)
      continue
    }
    const prev = segmentPivots[segmentPivots.length - 1]
    const prev2 = segmentPivots[segmentPivots.length - 2]
    if (s.type === prev.type) {
      if ((s.type === 'high' && s.price > prev.price) || (s.type === 'low' && s.price < prev.price)) {
        segmentPivots[segmentPivots.length - 1] = s
      }
    } else if (s.index - prev.index >= 9 || Math.abs(s.price - prev.price) >= Math.abs(prev.price - prev2.price) * 0.65) {
      segmentPivots.push(s)
    }
  }
  const segmentHubs = buildHubsFromStrokes(segmentPivots, 'segment')

  // 4. Label 1B/2B/1S/2S candidate turning points (preserving turningTime vs confirmedTime)
  for (let i = 2; i < strokes.length; i++) {
    const cur = strokes[i]
    const prevSame = strokes[i - 2]
    if (cur.type === 'low') {
      if (cur.price < prevSame.price * 0.995) cur.label = '一买'
      else if (cur.price > prevSame.price * 1.003) cur.label = '二买'
    } else {
      if (cur.price > prevSame.price * 1.005) cur.label = '一卖'
      else if (cur.price < prevSame.price * 0.997) cur.label = '二卖'
    }
  }

  // 5. Breakout Anchored VWAP (prefer segment hub breakout if present, else stroke hub)
  const breakout = calcBreakoutVWAP(bars, segmentHubs.length > 0 ? segmentHubs : strokeHubs)

  // 6. Overall structural bias
  const lastBar = bars[bars.length - 1]
  const lastClose = lastBar.close
  const lastHub = strokeHubs[strokeHubs.length - 1] ?? null
  const recentHighs = strokes.filter(s => s.type === 'high').slice(-2)
  const recentLows = strokes.filter(s => s.type === 'low').slice(-2)

  let bias: '偏多' | '偏空' | '震荡' = '震荡'
  if (lastHub) {
    if (lastClose > lastHub.zg) bias = '偏多'
    else if (lastClose < lastHub.zd) bias = '偏空'
  } else if (recentHighs.length === 2 && recentLows.length === 2) {
    if (recentHighs[1].price > recentHighs[0].price && recentLows[1].price > recentLows[0].price) bias = '偏多'
    else if (recentHighs[1].price < recentHighs[0].price && recentLows[1].price < recentLows[0].price) bias = '偏空'
  }

  // 7. Actionable Long / Short Trade Plans (separating distance-to-zone vs waiting-for-close confirmation)
  const atrArr = calcATR(bars, 14)
  const atr = atrArr[atrArr.length - 1] ?? lastClose * 0.015
  const recentSwingLow = recentLows.length > 0 ? recentLows[recentLows.length - 1].price : lastClose - 2 * atr
  const recentSwingHigh = recentHighs.length > 0 ? recentHighs[recentHighs.length - 1].price : lastClose + 2 * atr

  // Long Plan
  const lEntryHigh = lastHub ? Math.min(lastClose, lastHub.zg * 1.004) : lastClose * 0.997
  const lEntryLow = Math.max(recentSwingLow + 0.25 * atr, lEntryHigh - 0.8 * atr)
  const lStop = Math.min(recentSwingLow - 0.35 * atr, lEntryLow - 1.1 * atr)
  const lRisk = Math.max(lEntryHigh - lStop, atr * 0.6)
  const lTp1 = lEntryHigh + lRisk * 1.6
  const lTp2 = lEntryHigh + lRisk * 2.8
  const lInZone = lastClose >= lEntryLow && lastClose <= lEntryHigh
  const lDistPct = lInZone
    ? 0
    : lastClose > lEntryHigh
      ? Number((((lEntryHigh - lastClose) / lastClose) * 100).toFixed(2))
      : Number((((lEntryLow - lastClose) / lastClose) * 100).toFixed(2))
  const lTrigger: TradePlan['triggerTag'] = lastClose > lEntryHigh ? '回踩' : '突破'

  const longPlan: TradePlan = {
    side: 'long',
    bias,
    entryLow: lEntryLow,
    entryHigh: lEntryHigh,
    confirmPrice: lEntryHigh,
    stopLoss: lStop,
    tp1: lTp1,
    tp2: lTp2,
    rrRatio: Number(((lTp1 - lEntryHigh) / lRisk).toFixed(2)),
    distancePct: lDistPct,
    waitingCloseConfirm: lInZone,
    triggerTag: lTrigger,
    statusLabel: lInZone
      ? `已入做多区（${lTrigger}）· 等待本周期收盘确认`
      : `距做多区 ${Math.abs(lDistPct).toFixed(2)}%（${lTrigger}触发）`,
  }

  // Short Plan
  const sEntryLowRaw = lastHub ? Math.max(lastClose, lastHub.zd * 0.996) : lastClose * 1.003
  const sEntryHighRaw = Math.min(recentSwingHigh - 0.25 * atr, sEntryLowRaw + 0.8 * atr)
  const sEntryLow = Math.min(sEntryLowRaw, sEntryHighRaw)
  const sEntryHigh = Math.max(sEntryLowRaw, sEntryHighRaw)
  const sStop = Math.max(recentSwingHigh + 0.35 * atr, sEntryHigh + 1.1 * atr)
  const sRisk = Math.max(sStop - sEntryLow, atr * 0.6)
  const sTp1 = Math.max(0.01, sEntryLow - sRisk * 1.6)
  const sTp2 = Math.max(0.01, sEntryLow - sRisk * 2.8)
  const sInZone = lastClose >= sEntryLow && lastClose <= sEntryHigh
  const sDistPct = sInZone
    ? 0
    : lastClose < sEntryLow
      ? Number((((sEntryLow - lastClose) / lastClose) * 100).toFixed(2))
      : Number((((sEntryHigh - lastClose) / lastClose) * 100).toFixed(2))
  const sTrigger: TradePlan['triggerTag'] = lastClose < sEntryLow ? '反弹' : '跌破'

  const shortPlan: TradePlan = {
    side: 'short',
    bias,
    entryLow: sEntryLow,
    entryHigh: sEntryHigh,
    confirmPrice: sEntryLow,
    stopLoss: sStop,
    tp1: sTp1,
    tp2: sTp2,
    rrRatio: Number(((sEntryLow - sTp1) / sRisk).toFixed(2)),
    distancePct: sDistPct,
    waitingCloseConfirm: sInZone,
    triggerTag: sTrigger,
    statusLabel: sInZone
      ? `已入做空区（${sTrigger}）· 等待本周期收盘确认`
      : `距做空区 ${Math.abs(sDistPct).toFixed(2)}%（${sTrigger}触发）`,
  }

  return {
    strokes,
    hubs: strokeHubs,
    strokeHubs,
    segmentHubs,
    breakout,
    bias,
    longPlan,
    shortPlan,
    regime,
    rvol,
  }
}
