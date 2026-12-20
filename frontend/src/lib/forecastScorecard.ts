import type { OhlcvBar, TradePlan } from './trendEngine'

export type ScorecardOutcomeStatus =
  | 'pending'
  | 'target1'
  | 'target2'
  | 'invalidated'
  | 'expired'
  | 'ambiguous'

export interface DirectionScorecardRecord {
  id: string
  symbol: string
  market: string
  interval: string
  side: 'long' | 'short'
  bias: string
  regimeState: string
  createdAt: number
  signalBarTime: number
  entryPrice: number
  stopLoss: number
  tp1: number
  tp2: number
  feeBps: number
  slippageBps: number
  /** Deterministic FNV-1a hex fingerprint of OHLCV input bars at record time */
  inputFingerprint: string
  horizonBars: number
}

export interface EvaluatedScorecardRecord extends DirectionScorecardRecord {
  status: ScorecardOutcomeStatus
  barsElapsed: number
  exitPrice: number | null
  exitBarTime: number | null
  netReturnPct: number | null
  resolutionNote: string
}

const STORAGE_KEY = 'aura_direction_scorecard_v1'
const MAX_RECORDS = 120
export const DEFAULT_FEE_BPS = 5
export const DEFAULT_SLIPPAGE_BPS = 3
export const DEFAULT_HORIZON_BARS = 12

/**
 * Deterministic 64-bit-equivalent dual FNV-1a hex fingerprint over OHLCV bars
 * to audit that historical bars were not retroactively altered.
 */
export function computeInputFingerprint(bars: readonly OhlcvBar[]): string {
  let h1 = 0x811c9dc5
  let h2 = 0x01000193
  const slice = bars.slice(-60)
  for (const b of slice) {
    const row = `${b.time}|${b.open}|${b.high}|${b.low}|${b.close}|${b.volume}|${b.closed ?? 1}`
    for (let i = 0; i < row.length; i++) {
      const c = row.charCodeAt(i)
      h1 ^= c
      h1 = Math.imul(h1, 0x01000193)
      h2 ^= c + (i & 7)
      h2 = Math.imul(h2, 0x85ebca6b)
    }
  }
  return `${(h1 >>> 0).toString(16).padStart(8, '0')}${(h2 >>> 0).toString(16).padStart(8, '0')}`
}

export function loadScorecardRecords(): DirectionScorecardRecord[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export function saveScorecardRecords(records: DirectionScorecardRecord[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(records.slice(0, MAX_RECORDS)))
  } catch {
    // ignore storage quota errors
  }
}

export function createScorecardRecord(params: {
  symbol: string
  market: string
  interval: string
  plan: TradePlan
  regimeState: string
  bars: readonly OhlcvBar[]
}): DirectionScorecardRecord | null {
  const closed = params.bars.filter(b => b.closed !== false)
  const last = closed[closed.length - 1] ?? params.bars[params.bars.length - 1]
  if (!last) return null
  return {
    id: `sc-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
    symbol: params.symbol,
    market: params.market,
    interval: params.interval,
    side: params.plan.side,
    bias: params.plan.bias,
    regimeState: params.regimeState,
    createdAt: Date.now(),
    signalBarTime: last.time,
    entryPrice: last.close,
    stopLoss: params.plan.stopLoss,
    tp1: params.plan.tp1,
    tp2: params.plan.tp2,
    feeBps: DEFAULT_FEE_BPS,
    slippageBps: DEFAULT_SLIPPAGE_BPS,
    inputFingerprint: computeInputFingerprint(params.bars),
    horizonBars: DEFAULT_HORIZON_BARS,
  }
}

function calcNetReturnPct(
  side: 'long' | 'short',
  entry: number,
  exit: number,
  feeBps: number,
  slippageBps: number,
): number {
  if (entry <= 0) return 0
  const gross = side === 'long' ? ((exit - entry) / entry) * 100 : ((entry - exit) / entry) * 100
  // Round-trip fee + slippage cost in %
  const roundTripCostPct = ((feeBps + slippageBps) * 2) / 100
  return Number((gross - roundTripCostPct).toFixed(2))
}

/**
 * Evaluates a saved directional judgment over the subsequent `horizonBars` (default 12)
 * complete closed candles. If a single candle touches both stopLoss and tp1, resolves
 * precedence using optional same-source 1m bars or honestly marks `ambiguous` (先后不明).
 */
export function evaluateScorecardRecord(
  rec: DirectionScorecardRecord,
  bars: readonly OhlcvBar[],
  minuteBars?: readonly OhlcvBar[],
): EvaluatedScorecardRecord {
  const closed = bars.filter(b => b.closed !== false && b.time > rec.signalBarTime)
  const horizon = Math.max(1, rec.horizonBars || DEFAULT_HORIZON_BARS)
  const windowBars = closed.slice(0, horizon)
  const isLong = rec.side === 'long'

  for (let i = 0; i < windowBars.length; i++) {
    const b = windowBars[i]
    const hitStop = isLong ? b.low <= rec.stopLoss : b.high >= rec.stopLoss
    const hitTp1 = isLong ? b.high >= rec.tp1 : b.low <= rec.tp1
    const hitTp2 = isLong ? b.high >= rec.tp2 : b.low <= rec.tp2

    if (hitStop && hitTp1) {
      // Attempt 1m tie-breaking if same-source minute bars are available
      if (minuteBars && minuteBars.length > 0) {
        const nextBarTime = windowBars[i + 1]?.time ?? (b.time + 86400)
        const sub = minuteBars.filter(m => m.time >= b.time && m.time < nextBarTime)
        for (const m of sub) {
          const mStop = isLong ? m.low <= rec.stopLoss : m.high >= rec.stopLoss
          const mTp1 = isLong ? m.high >= rec.tp1 : m.low <= rec.tp1
          if (mStop && mTp1) {
            return {
              ...rec,
              status: 'ambiguous',
              barsElapsed: i + 1,
              exitPrice: null,
              exitBarTime: b.time,
              netReturnPct: null,
              resolutionNote: '同分钟同时触及止盈与止损 · 先后不明',
            }
          }
          if (mStop) {
            return {
              ...rec,
              status: 'invalidated',
              barsElapsed: i + 1,
              exitPrice: rec.stopLoss,
              exitBarTime: b.time,
              netReturnPct: calcNetReturnPct(rec.side, rec.entryPrice, rec.stopLoss, rec.feeBps, rec.slippageBps),
              resolutionNote: '1m 仲裁：先触及止损',
            }
          }
          if (mTp1) {
            return {
              ...rec,
              status: 'target1',
              barsElapsed: i + 1,
              exitPrice: rec.tp1,
              exitBarTime: b.time,
              netReturnPct: calcNetReturnPct(rec.side, rec.entryPrice, rec.tp1, rec.feeBps, rec.slippageBps),
              resolutionNote: '1m 仲裁：先触及第一止盈',
            }
          }
        }
      }
      return {
        ...rec,
        status: 'ambiguous',
        barsElapsed: i + 1,
        exitPrice: null,
        exitBarTime: b.time,
        netReturnPct: null,
        resolutionNote: '同根 K 线同时触及止盈止损 · 先后不明',
      }
    }

    if (hitStop) {
      return {
        ...rec,
        status: 'invalidated',
        barsElapsed: i + 1,
        exitPrice: rec.stopLoss,
        exitBarTime: b.time,
        netReturnPct: calcNetReturnPct(rec.side, rec.entryPrice, rec.stopLoss, rec.feeBps, rec.slippageBps),
        resolutionNote: `第 ${i + 1} 根 K 线触及止损`,
      }
    }
    if (hitTp2) {
      return {
        ...rec,
        status: 'target2',
        barsElapsed: i + 1,
        exitPrice: rec.tp2,
        exitBarTime: b.time,
        netReturnPct: calcNetReturnPct(rec.side, rec.entryPrice, rec.tp2, rec.feeBps, rec.slippageBps),
        resolutionNote: `第 ${i + 1} 根 K 线直达第二止盈`,
      }
    }
    if (hitTp1) {
      return {
        ...rec,
        status: 'target1',
        barsElapsed: i + 1,
        exitPrice: rec.tp1,
        exitBarTime: b.time,
        netReturnPct: calcNetReturnPct(rec.side, rec.entryPrice, rec.tp1, rec.feeBps, rec.slippageBps),
        resolutionNote: `第 ${i + 1} 根 K 线达成第一止盈`,
      }
    }
  }

  if (windowBars.length >= horizon) {
    const endBar = windowBars[horizon - 1]
    return {
      ...rec,
      status: 'expired',
      barsElapsed: horizon,
      exitPrice: endBar.close,
      exitBarTime: endBar.time,
      netReturnPct: calcNetReturnPct(rec.side, rec.entryPrice, endBar.close, rec.feeBps, rec.slippageBps),
      resolutionNote: `走完 ${horizon} 根完整 K 线到期结算`,
    }
  }

  return {
    ...rec,
    status: 'pending',
    barsElapsed: windowBars.length,
    exitPrice: null,
    exitBarTime: null,
    netReturnPct: null,
    resolutionNote: `核验中 (${windowBars.length}/${horizon} 根)`,
  }
}
