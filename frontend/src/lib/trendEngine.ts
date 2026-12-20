/**
 * Trend Workbench Core Engine:
 * - Technical Indicators (SMA, EMA, BOLL, VWAP, SuperTrend, MACD, RSI, KDJ)
 * - Chan-Theory / Trend Structure Detection (Fractals -> Strokes/笔 -> Central Hubs/中枢 -> 1B/2B/1S/2S)
 * - Actionable Long / Short Trade Plan (Entry Zone, Confirm Price, Stop Loss, TP1, TP2, R:R)
 */

export interface OhlcvBar {
  time: number // Unix seconds
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export interface StrokePoint {
  index: number
  time: number
  price: number
  type: 'high' | 'low'
  label?: string
}

export interface CentralHub {
  startIndex: number
  endIndex: number
  zg: number // Hub Upper bound (中枢上沿)
  zd: number // Hub Lower bound (中枢下沿)
  gg: number // Highest point in hub
  dd: number // Lowest point in hub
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
  distancePct: number
  statusLabel: string
}

export interface TrendStructure {
  strokes: StrokePoint[]
  hubs: CentralHub[]
  bias: '偏多' | '偏空' | '震荡'
  longPlan: TradePlan | null
  shortPlan: TradePlan | null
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
  let ema = values[0]
  for (let i = 0; i < values.length; i++) {
    if (i === 0) {
      ema = values[0]
    } else {
      ema = values[i] * k + ema * (1 - k)
    }
    if (i >= period - 1) out[i] = ema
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
  return { upper, mid, lower }
}

export function calcVWAP(bars: OhlcvBar[]): Array<number | null> {
  const out: Array<number | null> = new Array(bars.length).fill(null)
  let cumPV = 0
  let cumV = 0
  for (let i = 0; i < bars.length; i++) {
    const tp = (bars[i].high + bars[i].low + bars[i].close) / 3
    const v = Math.max(bars[i].volume, 1e-6)
    cumPV += tp * v
    cumV += v
    out[i] = cumPV / cumV
  }
  return out
}

export function calcATR(bars: OhlcvBar[], period = 14): Array<number | null> {
  const out: Array<number | null> = new Array(bars.length).fill(null)
  if (bars.length === 0) return out
  const tr: number[] = []
  for (let i = 0; i < bars.length; i++) {
    if (i === 0) {
      tr.push(bars[i].high - bars[i].low)
    } else {
      const prevC = bars[i - 1].close
      tr.push(
        Math.max(
          bars[i].high - bars[i].low,
          Math.abs(bars[i].high - prevC),
          Math.abs(bars[i].low - prevC),
        ),
      )
    }
  }
  let rma = 0
  for (let i = 0; i < tr.length; i++) {
    if (i < period) {
      rma += tr[i]
      if (i === period - 1) {
        rma /= period
        out[i] = rma
      }
    } else {
      rma = (rma * (period - 1) + tr[i]) / period
      out[i] = rma
    }
  }
  return out
}

export function calcSuperTrend(bars: OhlcvBar[], period = 10, mult = 3) {
  const atr = calcATR(bars, period)
  const line: Array<number | null> = new Array(bars.length).fill(null)
  const dir: Array<1 | -1> = new Array(bars.length).fill(1)
  let upperBand = 0
  let lowerBand = 0
  for (let i = 0; i < bars.length; i++) {
    const a = atr[i]
    if (a == null) continue
    const hl2 = (bars[i].high + bars[i].low) / 2
    const basicUpper = hl2 + mult * a
    const basicLower = hl2 - mult * a
    if (i === period - 1) {
      upperBand = basicUpper
      lowerBand = basicLower
      dir[i] = bars[i].close >= hl2 ? 1 : -1
    } else {
      const prevClose = bars[i - 1].close
      upperBand = basicUpper < upperBand || prevClose > upperBand ? basicUpper : upperBand
      lowerBand = basicLower > lowerBand || prevClose < lowerBand ? basicLower : lowerBand
      const prevDir = dir[i - 1]
      if (prevDir === 1 && bars[i].close < lowerBand) dir[i] = -1
      else if (prevDir === -1 && bars[i].close > upperBand) dir[i] = 1
      else dir[i] = prevDir
    }
    line[i] = dir[i] === 1 ? lowerBand : upperBand
  }
  return { line, dir }
}

export function calcMACD(values: number[], fast = 12, slow = 26, signal = 9) {
  const emaFast = calcEMA(values, fast)
  const emaSlow = calcEMA(values, slow)
  const dif: Array<number | null> = values.map((_, i) =>
    emaFast[i] != null && emaSlow[i] != null ? emaFast[i]! - emaSlow[i]! : null,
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
 * Chan-Theory / Structural Trend Detector (Fractals -> Strokes -> Central Hubs -> Trade Plans)
 */
export function computeTrendStructure(bars: OhlcvBar[], lookback = 3): TrendStructure {
  if (bars.length < 15) {
    return { strokes: [], hubs: [], bias: '震荡', longPlan: null, shortPlan: null }
  }

  // 1. Swing Fractals (顶底分型)
  const rawPivots: StrokePoint[] = []
  for (let i = lookback; i < bars.length - lookback; i++) {
    let isHigh = true
    let isLow = true
    for (let j = i - lookback; j <= i + lookback; j++) {
      if (j === i) continue
      if (bars[j].high >= bars[i].high) isHigh = false
      if (bars[j].low <= bars[i].low) isLow = false
    }
    if (isHigh) {
      rawPivots.push({ index: i, time: bars[i].time, price: bars[i].high, type: 'high' })
    } else if (isLow) {
      rawPivots.push({ index: i, time: bars[i].time, price: bars[i].low, type: 'low' })
    }
  }

  // 2. Enforce strictly alternating High-Low strokes (笔) with minimum bar separation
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

  // 3. Detect Central Hubs (中枢): 3 consecutive strokes overlapping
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
      // Extend hub while subsequent strokes overlap [zd, zg]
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
      hubs.push({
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

  // 4. Label 1B/2B/1S/2S candidate turning points on strokes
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

  // 5. Overall structural bias
  const lastBar = bars[bars.length - 1]
  const lastClose = lastBar.close
  const lastHub = hubs[hubs.length - 1] ?? null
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

  // 6. Actionable Long / Short Trade Plans (mirroring trend-workbench right-margin plan boxes)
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
  const lDistPct = ((lEntryHigh - lastClose) / lastClose) * 100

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
    statusLabel:
      lastClose >= lEntryLow && lastClose <= lEntryHigh
        ? '已进入做多区间 · 等收盘确认'
        : lastClose > lEntryHigh
          ? '高于入场区 · 等回踩确认'
          : '低于入场区 · 观察支撑',
  }

  // Short Plan
  const sEntryLow = lastHub ? Math.max(lastClose, lastHub.zd * 0.996) : lastClose * 1.003
  const sEntryHigh = Math.min(recentSwingHigh - 0.25 * atr, sEntryLow + 0.8 * atr)
  const sStop = Math.max(recentSwingHigh + 0.35 * atr, sEntryHigh + 1.1 * atr)
  const sRisk = Math.max(sStop - sEntryLow, atr * 0.6)
  const sTp1 = Math.max(0.01, sEntryLow - sRisk * 1.6)
  const sTp2 = Math.max(0.01, sEntryLow - sRisk * 2.8)
  const sDistPct = ((sEntryLow - lastClose) / lastClose) * 100

  const shortPlan: TradePlan = {
    side: 'short',
    bias,
    entryLow: Math.min(sEntryLow, sEntryHigh),
    entryHigh: Math.max(sEntryLow, sEntryHigh),
    confirmPrice: Math.min(sEntryLow, sEntryHigh),
    stopLoss: sStop,
    tp1: sTp1,
    tp2: sTp2,
    rrRatio: Number(((sEntryLow - sTp1) / sRisk).toFixed(2)),
    distancePct: sDistPct,
    statusLabel:
      lastClose >= Math.min(sEntryLow, sEntryHigh) && lastClose <= Math.max(sEntryLow, sEntryHigh)
        ? '已进入做空区间 · 等收盘确认'
        : lastClose < sEntryLow
          ? '低于入场区 · 等反弹确认'
          : '高于入场区 · 观察阻力',
  }

  return { strokes, hubs, bias, longPlan, shortPlan }
}
